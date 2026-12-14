"""Object storage for app files: drafts (workspace), immutable versions and gate screenshots.

S3 (any S3-compatible endpoint) when DAYBREAK_S3_BUCKET is set; otherwise a local folder with the same semantics,
for zero-setup development and tests. Keys look like apps/<app_id>/versions/<n>/index.html.
"""
from __future__ import annotations  # a method named `list` would otherwise shadow the builtin in annotations

import posixpath
from pathlib import Path
from typing import Protocol

from daybreak.config import Settings


class ObjectStore(Protocol):
    kind: str

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None: ...

    def get(self, key: str) -> bytes | None: ...

    def list(self, prefix: str) -> list[str]: ...

    def delete(self, keys: list[str]) -> None: ...


def clean_key(key: str) -> str:
    norm = posixpath.normpath(key.lstrip("/"))
    if norm in ("", ".") or norm.startswith("..") or "/../" in f"/{norm}/":
        raise ValueError(f"bad object key {key!r}")
    return norm


class LocalObjectStore:
    kind = "local"

    def __init__(self, root: Path):
        self.root = root.resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        p = (self.root / clean_key(key)).resolve()
        if not p.is_relative_to(self.root):
            raise ValueError(f"bad object key {key!r}")
        return p

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(data)

    def get(self, key: str) -> bytes | None:
        p = self._path(key)
        return p.read_bytes() if p.is_file() else None

    def list(self, prefix: str) -> list[str]:
        base = self.root / clean_key(prefix) if prefix.strip("/") else self.root
        if not base.exists():
            return []
        return sorted(str(p.relative_to(self.root)) for p in base.rglob("*") if p.is_file())

    def delete(self, keys: list[str]) -> None:
        for k in keys:
            self._path(k).unlink(missing_ok=True)


class S3ObjectStore:
    kind = "s3"

    def __init__(self, bucket: str, endpoint_url: str | None = None, prefix: str = "",
                 access_key: str | None = None, secret_key: str | None = None, region: str | None = None):
        import boto3
        from botocore.config import Config

        self.bucket = bucket
        self.prefix = prefix.strip("/") + "/" if prefix.strip("/") else ""
        creds = {"aws_access_key_id": access_key, "aws_secret_access_key": secret_key} if access_key else {}
        self._s3 = boto3.client("s3", endpoint_url=endpoint_url, region_name=region or "us-east-1",
                                config=Config(retries={"max_attempts": 5, "mode": "standard"},
                                              s3={"addressing_style": "path"}), **creds)
        self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        from botocore.exceptions import ClientError

        try:
            self._s3.head_bucket(Bucket=self.bucket)
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") not in ("404", "NoSuchBucket", "NotFound"):
                raise
            self._s3.create_bucket(Bucket=self.bucket)

    def _k(self, key: str) -> str:
        return self.prefix + clean_key(key)

    def put(self, key: str, data: bytes, content_type: str | None = None) -> None:
        extra = {"ContentType": content_type} if content_type else {}
        self._s3.put_object(Bucket=self.bucket, Key=self._k(key), Body=data, **extra)

    def get(self, key: str) -> bytes | None:
        from botocore.exceptions import ClientError

        try:
            return self._s3.get_object(Bucket=self.bucket, Key=self._k(key))["Body"].read()
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("NoSuchKey", "404", "NotFound"):
                return None
            raise

    def list(self, prefix: str) -> list[str]:
        full = self.prefix + (clean_key(prefix) + "/" if prefix.strip("/") else "")
        out = []
        for page in self._s3.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=full):
            out += [o["Key"][len(self.prefix):] for o in page.get("Contents", [])]
        return sorted(out)

    def delete(self, keys: list[str]) -> None:
        for i in range(0, len(keys), 1000):
            batch = [{"Key": self._k(k)} for k in keys[i:i + 1000]]
            if batch:
                self._s3.delete_objects(Bucket=self.bucket, Delete={"Objects": batch, "Quiet": True})


def open_object_store(settings: Settings) -> ObjectStore:
    if settings.s3_bucket:
        return S3ObjectStore(settings.s3_bucket, settings.s3_endpoint_url, settings.s3_prefix,
                             settings.s3_access_key, settings.s3_secret_key, settings.s3_region)
    return LocalObjectStore(settings.data_dir / "objects")
