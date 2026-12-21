"""Immutable WORM-style blob storage abstraction (Local FS default; S3/MinIO compatible)."""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Protocol


class BlobStore(Protocol):
    async def put_immutable(self, sha256: str, ext: str, content: bytes) -> str:
        """Persist original bytes and return blob_uri."""
        ...

    async def get_bytes(self, blob_uri: str) -> bytes:
        """Read bytes for a previously stored blob_uri."""
        ...


class LocalWormBlobStore:
    """Stores original documents keyed by SHA-256 on local disk (write-once)."""

    def __init__(self, root_dir: str | Path | None = None) -> None:
        self.root = Path(root_dir or os.getenv("BLOB_LOCAL_DIR", "./data/originals")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    async def put_immutable(self, sha256: str, ext: str, content: bytes) -> str:
        actual = hashlib.sha256(content).hexdigest()
        if actual != sha256:
            raise ValueError(f"SHA-256 mismatch: expected {sha256}, got {actual}")

        clean_ext = ext.lstrip(".").lower() or "bin"
        subdir = self.root / sha256[:2]
        subdir.mkdir(parents=True, exist_ok=True)
        target = subdir / f"{sha256}.{clean_ext}"
        if not target.exists():
            target.write_bytes(content)
        return f"local://{sha256[:2]}/{sha256}.{clean_ext}"

    async def get_bytes(self, blob_uri: str) -> bytes:
        if not blob_uri.startswith("local://"):
            raise ValueError(f"Unsupported local blob URI: {blob_uri}")
        rel = blob_uri.removeprefix("local://")
        path = (self.root / rel).resolve()
        if self.root not in path.parents:
            raise ValueError("Invalid blob path traversal")
        return path.read_bytes()
