"""File storage: a local folder for development, Cloudflare R2 for production."""

from __future__ import annotations

import asyncio
import hashlib
import io
import re
import time
from pathlib import Path
from typing import Any

import boto3
import imagehash
import jwt
import magic
from botocore.client import Config
from botocore.exceptions import ClientError
from PIL import Image, UnidentifiedImageError

from app.application.ports import SniffedFile

PUT_SECONDS = 600
GET_SECONDS = 300
Image.MAX_IMAGE_PIXELS = 50_000_000  # refuse images built to exhaust memory
KEY = re.compile(r"[0-9a-f-]{36}/[0-9a-f-]{36}")


def _inspect(content: bytes) -> SniffedFile:
    mime = magic.from_buffer(content[:8192], mime=True)
    phash = None
    if mime.startswith("image/"):
        try:
            with Image.open(io.BytesIO(content)) as image:
                phash = str(imagehash.phash(image))
        except (UnidentifiedImageError, OSError, Image.DecompressionBombError):
            mime = "application/octet-stream"  # says it is an image but does not open as one
    return SniffedFile(mime, len(content), hashlib.sha256(content).hexdigest(), phash)


class LocalStorage:
    """Files in a folder, with signed links served by this API. Not for production."""

    def __init__(self, folder: Path, public_url: str, key: str) -> None:
        self._folder = folder
        self._url = public_url.rstrip("/")
        self._key = hashlib.sha256(f"local-storage:{key}".encode()).hexdigest()

    def _path(self, key: str) -> Path:
        if not KEY.fullmatch(key):
            raise ValueError("invalid storage key")
        return self._folder / key

    def _link(self, key: str, action: str, mime: str, seconds: int, size: int = 0) -> str:
        token = jwt.encode({"key": key, "act": action, "mime": mime, "size": size,
                            "exp": int(time.time()) + seconds}, self._key, "HS256")
        return f"{self._url}/api/v1/media/local/{token}"

    def open_link(self, token: str, action: str) -> dict[str, Any] | None:
        """Return the claims of a valid link, or ``None``."""
        try:
            claims: dict[str, Any] = jwt.decode(token, self._key, ["HS256"])
        except jwt.InvalidTokenError:
            return None
        return claims if claims.get("act") == action else None

    async def upload_url(self, key: str, mime: str, size: int) -> str:
        return self._link(key, "put", mime, PUT_SECONDS, size)

    async def download_url(self, key: str, mime: str) -> str:
        return self._link(key, "get", mime, GET_SECONDS)

    async def write(self, key: str, content: bytes) -> None:
        path = self._path(key)

        def save() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)

        await asyncio.to_thread(save)

    async def read(self, key: str) -> bytes | None:
        try:
            return await asyncio.to_thread(self._path(key).read_bytes)
        except FileNotFoundError:
            return None

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._path(key).unlink, True)

    async def inspect(self, content: bytes) -> SniffedFile:
        return await asyncio.to_thread(_inspect, content)


class R2Storage:
    """Cloudflare R2 through its S3 API. Phones upload and download directly with signed links."""

    def __init__(self, account_id: str, access_key: str, secret_key: str, bucket: str) -> None:
        self._bucket = bucket
        self._s3 = boto3.client(
            "s3", endpoint_url=f"https://{account_id}.r2.cloudflarestorage.com",
            aws_access_key_id=access_key, aws_secret_access_key=secret_key, region_name="auto",
            config=Config(signature_version="s3v4", connect_timeout=5, read_timeout=30,
                          retries={"max_attempts": 3}))

    async def upload_url(self, key: str, mime: str, size: int) -> str:
        # Type and length are signed, so a different file is refused by R2 itself.
        return await asyncio.to_thread(
            self._s3.generate_presigned_url, "put_object", ExpiresIn=PUT_SECONDS,
            Params={"Bucket": self._bucket, "Key": key, "ContentType": mime,
                    "ContentLength": size})

    async def download_url(self, key: str, mime: str) -> str:
        return await asyncio.to_thread(
            self._s3.generate_presigned_url, "get_object", ExpiresIn=GET_SECONDS,
            Params={"Bucket": self._bucket, "Key": key, "ResponseContentType": mime})

    async def read(self, key: str) -> bytes | None:
        def load() -> bytes | None:
            try:
                body: bytes = self._s3.get_object(Bucket=self._bucket, Key=key)["Body"].read()
                return body
            except ClientError as exc:
                if exc.response["Error"]["Code"] in ("NoSuchKey", "404"):
                    return None
                raise

        return await asyncio.to_thread(load)

    async def delete(self, key: str) -> None:
        await asyncio.to_thread(self._s3.delete_object, Bucket=self._bucket, Key=key)

    async def inspect(self, content: bytes) -> SniffedFile:
        return await asyncio.to_thread(_inspect, content)
