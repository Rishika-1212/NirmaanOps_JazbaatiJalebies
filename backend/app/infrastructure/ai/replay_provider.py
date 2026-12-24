"""Deterministic provider for demos and tests, keyed by the input's SHA-256.

It answers only for inputs that were registered beforehand; anything else is an
error, never a made-up result. Register a real recording or photo with::

    python -m app.infrastructure.ai.replay_provider --input note.webm \\
        --kind TURN --candidate candidate.json --name my-note --dir ../fixtures/replay
"""

from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
from typing import Literal

from pydantic import ValidationError

from app.infrastructure.ai.ports import (
    CANDIDATE_MODELS,
    AIInvalidOutputError,
    AIUnavailableError,
    ExtractionKind,
    ExtractionRequest,
    ExtractionResult,
    check_media,
)
from app.infrastructure.ai.prompts import load_prompt
from app.infrastructure.ai.schemas import (
    SCHEMA_VERSION,
    AIModel,
    DocumentCandidate,
    TurnCandidate,
    TwistPrimitiveBatch,
)

REPLAY_MODEL_ID = "replay-fixture"


class ReplayFixture(AIModel):
    name: str
    kind: ExtractionKind
    input_sha256: str
    prompt_version: str
    schema_version: str
    provider: Literal["replay"] = "replay"
    candidate: TurnCandidate | DocumentCandidate | TwistPrimitiveBatch


class ReplayProvider:
    def __init__(self, directory: Path, *, app_env: str) -> None:
        if app_env.strip().lower() in {"production", "prod"}:
            raise RuntimeError("the replay provider is blocked in production")
        self._directory = directory

    async def extract(self, request: ExtractionRequest) -> ExtractionResult:
        check_media(request)
        digest = request.content_sha256
        path = self._directory / f"{digest}.json"
        if not path.is_file():
            raise AIUnavailableError(f"no replay fixture for input {digest[:12]}")
        try:
            fixture = ReplayFixture.model_validate_json(path.read_text(encoding="utf-8"))
        except ValidationError as error:
            raise AIInvalidOutputError(f"replay fixture {digest[:12]} is invalid") from error
        prompt = load_prompt(request.kind)
        if (
            fixture.input_sha256 != digest
            or fixture.kind is not request.kind
            or not isinstance(fixture.candidate, CANDIDATE_MODELS[request.kind])
        ):
            raise AIInvalidOutputError(f"replay fixture {digest[:12]} does not fit the request")
        if (fixture.prompt_version, fixture.schema_version) != (prompt.version, SCHEMA_VERSION):
            raise AIInvalidOutputError(f"replay fixture {digest[:12]} is out of date")
        return ExtractionResult(
            candidate=fixture.candidate,
            provider="replay",
            model_id=REPLAY_MODEL_ID,
            prompt_version=fixture.prompt_version,
            schema_version=fixture.schema_version,
            input_sha256=digest,
            latency_ms=0,
            attempts=0,
        )


def write_fixture(
    directory: Path, *, name: str, kind: ExtractionKind, data: bytes, candidate_json: str
) -> Path:
    """Validate a candidate and store it under the hash of its input."""
    digest = hashlib.sha256(data).hexdigest()
    fixture = ReplayFixture(
        name=name,
        kind=kind,
        input_sha256=digest,
        prompt_version=load_prompt(kind).version,
        schema_version=SCHEMA_VERSION,
        candidate=CANDIDATE_MODELS[kind].model_validate_json(candidate_json),
    )
    path = directory / f"{digest}.json"
    path.write_text(fixture.model_dump_json(indent=2) + "\n", encoding="utf-8")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(description="Register a replay fixture.")
    parser.add_argument("--input", type=Path, required=True, help="audio, image, PDF or .txt file")
    parser.add_argument("--kind", type=ExtractionKind, choices=list(ExtractionKind), required=True)
    parser.add_argument("--candidate", type=Path, required=True, help="expected model output")
    parser.add_argument("--name", required=True)
    parser.add_argument("--dir", type=Path, required=True)
    args = parser.parse_args()
    path = write_fixture(
        args.dir,
        name=args.name,
        kind=args.kind,
        data=args.input.read_bytes(),
        candidate_json=args.candidate.read_text(encoding="utf-8"),
    )
    print(path)


if __name__ == "__main__":
    main()
