"""Gemini adapter for short recorded turns and document photos.

One ``generateContent`` request per input: no streaming, no Live API, no tools.
Per extraction there is at most one transport retry and one JSON repair.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from typing import Any, Final, Protocol

import httpx
from pydantic import SecretStr, ValidationError

from app.infrastructure.ai.ports import (
    CANDIDATE_MODELS,
    AIInvalidOutputError,
    AIUnavailableError,
    ExtractionKind,
    ExtractionRequest,
    ExtractionResult,
    check_media,
)
from app.infrastructure.ai.prompts import Prompt, load_prompt
from app.infrastructure.ai.schemas import Candidate, wire_schema

logger = logging.getLogger(__name__)

BASE_URL: Final = "https://generativelanguage.googleapis.com/v1beta"
VOICE_TIMEOUT_SECONDS: Final = 12.0
DOCUMENT_TIMEOUT_SECONDS: Final = 45.0
RETRY_DELAY_SECONDS: Final = 0.5
MAX_REPAIR_ECHO_CHARS: Final = 8000

CacheKey = tuple[str, str, str]


class ExtractionCache(Protocol):
    def get(self, key: CacheKey) -> ExtractionResult | None: ...

    def put(self, key: CacheKey, result: ExtractionResult) -> None: ...


class MemoryCache:
    """Small LRU for one process. Swap in a shared store behind the same shape."""

    def __init__(self, capacity: int = 256) -> None:
        self._capacity = capacity
        self._items: OrderedDict[CacheKey, ExtractionResult] = OrderedDict()

    def get(self, key: CacheKey) -> ExtractionResult | None:
        result = self._items.get(key)
        if result is not None:
            self._items.move_to_end(key)
        return result

    def put(self, key: CacheKey, result: ExtractionResult) -> None:
        self._items[key] = result
        self._items.move_to_end(key)
        while len(self._items) > self._capacity:
            self._items.popitem(last=False)


class _Reply:
    __slots__ = ("input_tokens", "output_tokens", "text")

    def __init__(self, body: Any) -> None:
        if not isinstance(body, dict):
            raise AIInvalidOutputError("unexpected response shape")
        usage = body.get("usageMetadata") or {}
        self.input_tokens: int = int(usage.get("promptTokenCount") or 0)
        self.output_tokens: int = int(usage.get("candidatesTokenCount") or 0) + int(
            usage.get("thoughtsTokenCount") or 0
        )
        candidates = body.get("candidates") or []
        parts = ((candidates[0].get("content") or {}).get("parts") or []) if candidates else []
        # Empty when blocked or cut off; it then fails validation like bad JSON.
        self.text: str = "".join(
            part["text"]
            for part in parts
            if isinstance(part.get("text"), str) and not part.get("thought")
        )


class GeminiProvider:
    def __init__(
        self,
        *,
        api_key: SecretStr,
        model_id: str,
        client: httpx.AsyncClient,
        cache: ExtractionCache | None = None,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self._api_key = api_key
        self._model_id = model_id.removeprefix("models/")
        self._client = client
        self._cache = cache if cache is not None else MemoryCache()
        self._sleep = sleep

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        check_media(request)
        prompt = load_prompt(request.kind)
        key = (request.request_sha256, prompt.version, self._model_id)
        if (hit := self._cache.get(key)) is not None:
            return hit.model_copy(update={"cached": True, "latency_ms": 0, "attempts": 0})

        run = _Run(self, request, prompt)
        candidate = await run.candidate()
        result = ExtractionResult(
            candidate=candidate,
            provider="gemini",
            model_id=self._model_id,
            prompt_version=prompt.version,
            input_sha256=request.content_sha256,
            latency_ms=run.elapsed_ms(),
            input_tokens=run.input_tokens,
            output_tokens=run.output_tokens,
            attempts=run.attempts,
        )
        self._cache.put(key, result)
        return result

    async def post(self, body: dict[str, Any], timeout: float) -> httpx.Response:
        async with asyncio.timeout(timeout):
            return await self._client.post(
                f"{BASE_URL}/models/{self._model_id}:generateContent",
                headers={"x-goog-api-key": self._api_key.get_secret_value()},
                json=body,
                timeout=timeout,
            )

    async def pause(self) -> None:
        await self._sleep(RETRY_DELAY_SECONDS)


class _Run:
    """One extraction with its retry budget and token totals."""

    def __init__(
        self, provider: GeminiProvider, request: ExtractionRequest, prompt: Prompt
    ) -> None:
        self._provider = provider
        self._request = request
        self._prompt = prompt
        self._model = CANDIDATE_MODELS[request.kind]
        self._timeout = (
            DOCUMENT_TIMEOUT_SECONDS
            if request.kind is ExtractionKind.DOCUMENT
            else VOICE_TIMEOUT_SECONDS
        )
        self._retries_left = 1
        self._started = time.monotonic()
        self.attempts = 0
        self.input_tokens = 0
        self.output_tokens = 0

    def elapsed_ms(self) -> int:
        return int((time.monotonic() - self._started) * 1000)

    async def candidate(self) -> Candidate:
        status = "failed"
        try:
            text = await self._generate(self._body())
            try:
                result = self._model.model_validate_json(text)
            except ValidationError as error:
                repaired = await self._generate(self._body(broken=text, error=error))
                try:
                    result = self._model.model_validate_json(repaired)
                except ValidationError as final:
                    raise AIInvalidOutputError(
                        f"output did not match the schema ({final.error_count()} errors)"
                    ) from None
            status = "ok"
            return result
        finally:
            # Sizes and versions only: never the transcript, document text or key.
            logger.info(
                "ai_extraction kind=%s status=%s prompt=%s input=%s latency_ms=%d "
                "attempts=%d tokens_in=%d tokens_out=%d",
                self._request.kind,
                status,
                self._prompt.version,
                self._request.content_sha256[:12],
                self.elapsed_ms(),
                self.attempts,
                self.input_tokens,
                self.output_tokens,
            )

    def _body(
        self, *, broken: str | None = None, error: ValidationError | None = None
    ) -> dict[str, Any]:
        media = self._request.media
        source: dict[str, Any]
        if media is not None:
            data = base64.b64encode(media.data).decode("ascii")
            source = {"inlineData": {"mimeType": media.base_type, "data": data}}
        else:
            source = {
                "text": json.dumps({"untrusted_text": self._request.text}, ensure_ascii=False)
            }
        parts: list[dict[str, Any]] = [
            source,
            {"text": f"Extract from the data above. Likely language: {self._request.language}."},
        ]
        if broken is not None and error is not None:
            problems = [
                {"at": ".".join(map(str, item["loc"])), "problem": item["type"]}
                for item in error.errors(include_input=False, include_url=False)[:20]
            ]
            parts.append(
                {
                    "text": "A previous reply did not match the schema. Read the data again and "
                    "return valid JSON.\n"
                    + json.dumps(
                        {"previous_reply": broken[:MAX_REPAIR_ECHO_CHARS], "problems": problems},
                        ensure_ascii=False,
                    )
                }
            )
        return {
            "systemInstruction": {"parts": [{"text": self._prompt.text}]},
            "contents": [{"role": "user", "parts": parts}],
            "generationConfig": {
                "responseFormat": {
                    "text": {"mimeType": "APPLICATION_JSON", "schema": wire_schema(self._model)}
                }
            },
        }

    async def _generate(self, body: dict[str, Any]) -> str:
        while True:
            self.attempts += 1
            try:
                response = await self._provider.post(body, self._timeout)
            except (TimeoutError, httpx.TransportError) as error:
                problem = f"request failed: {type(error).__name__}"
            else:
                if response.status_code == 200:
                    try:
                        reply = _Reply(response.json())
                    except (ValueError, TypeError, AttributeError) as error:
                        raise AIInvalidOutputError("unreadable response") from error
                    self.input_tokens += reply.input_tokens
                    self.output_tokens += reply.output_tokens
                    return reply.text
                problem = f"provider returned HTTP {response.status_code}"
                if response.status_code != 429 and response.status_code < 500:
                    raise AIUnavailableError(problem)
            if self._retries_left == 0:
                raise AIUnavailableError(problem)
            self._retries_left -= 1
            await self._provider.pause()
