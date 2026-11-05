# File: apps/api/src/fidp_api/storage.py
"""Content-addressed artifact storage abstraction and local disk implementation."""

import hashlib
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse


class Storage(Protocol):
    """Protocol for storing and retrieving document and layout artifacts."""

    def put(self, user_id: str, content: bytes, ext: str) -> str:
        """Store bytes under a content-addressed URI and return the canonical URI."""
        ...

    def get(self, uri: str) -> bytes:
        """Retrieve stored content by URI. Raises FileNotFoundError if missing."""
        ...

    def delete(self, uri: str) -> None:
        """Remove content if it exists."""
        ...


class LocalStorage:
    """Stores files on the local filesystem partitioned by user and sha256 prefix."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir).resolve()
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            # Fallback gracefully to local directory if permissions are denied on root /data
            fallback = (Path.cwd() / "data" / "artifacts").resolve()
            fallback.mkdir(parents=True, exist_ok=True)
            self.base_dir = fallback

    def _resolve_path(self, uri: str) -> Path:
        parsed = urlparse(uri)
        path = Path(parsed.path) if parsed.scheme == "file" else Path(uri)

        # 1. Direct match: is path already within base_dir?
        try:
            resolved = path.resolve()
            if resolved.is_relative_to(self.base_dir):
                return resolved
        except (ValueError, RuntimeError):
            pass

        # 2. Cross-environment path re-anchoring:
        # Handles host vs Docker mount disparity (e.g. URI contains /data/artifacts/...)
        posix_str = path.as_posix()
        for marker in ("data/artifacts/", "artifacts/"):
            idx = posix_str.find(marker)
            if idx != -1:
                rel_part = posix_str[idx + len(marker) :].lstrip("/")
                candidate = (self.base_dir / rel_part).resolve()
                if candidate.is_relative_to(self.base_dir):
                    return candidate

        # 3. Path traversal detected or unauthorized escape attempt
        raise ValueError(f"Path traversal detected: {uri}")

    def put(self, user_id: str, content: bytes, ext: str) -> str:
        sha256 = hashlib.sha256(content).hexdigest()
        clean_ext = ext.lstrip(".").lower()
        prefix = sha256[:2]
        dest_dir = self.base_dir / user_id / prefix
        dest_dir.mkdir(parents=True, exist_ok=True)

        filename = f"{sha256}.{clean_ext}" if clean_ext else sha256
        file_path = dest_dir / filename

        if not file_path.exists():
            temp_path = dest_dir / f".tmp_{filename}_{hashlib.md5(content).hexdigest()[:6]}"
            temp_path.write_bytes(content)
            temp_path.replace(file_path)

        return f"file://{file_path.as_posix()}"

    def get(self, uri: str) -> bytes:
        path = self._resolve_path(uri)
        if not path.is_file():
            raise FileNotFoundError(f"Artifact not found: {uri}")
        return path.read_bytes()

    def delete(self, uri: str) -> None:
        try:
            path = self._resolve_path(uri)
            if path.is_file():
                path.unlink()
        except (FileNotFoundError, ValueError):
            pass
