# apps/api/src/fidp_api/storage.py
"""Content-addressed artifact storage abstraction and local disk implementation."""

import hashlib
import os
from pathlib import Path
from typing import Protocol
from urllib.parse import urlparse


class Storage(Protocol):
    def put(self, user_id: str, content: bytes, ext: str) -> str: ...
    def get(self, uri: str) -> bytes: ...
    def delete(self, uri: str) -> None: ...


class LocalStorage:
    """Stores files on the local filesystem partitioned by user and sha256 prefix."""

    def __init__(self, base_dir: Path | str) -> None:
        self.base_dir = Path(base_dir).resolve()
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            fallback = (Path.cwd() / "data" / "artifacts").resolve()
            fallback.mkdir(parents=True, exist_ok=True)
            self.base_dir = fallback

    def _extract_relative_artifact_path(self, uri_or_path: str) -> str | None:
        """Extracts '{user_id}/{prefix}/{filename}' from any stored absolute URI."""
        posix = uri_or_path.replace("\\", "/")
        for marker in ("/data/artifacts/", "/artifacts/", "data/artifacts/"):
            if marker in posix:
                return posix.split(marker, 1)[1].lstrip("/")
        return None

    def _resolve_path(self, uri: str) -> Path:
        parsed = urlparse(uri)
        raw_path = Path(parsed.path if parsed.scheme == "file" else uri)

        # 1. Direct match: path exists as-is
        try:
            resolved = raw_path.resolve()
            if resolved.is_file() and (
                resolved.is_relative_to(self.base_dir)
                or str(resolved).startswith("/data/artifacts")
            ):
                return resolved
        except (ValueError, RuntimeError):
            pass

        # 2. Re-anchor relative to current self.base_dir
        rel_part = self._extract_relative_artifact_path(raw_path.as_posix())
        if rel_part:
            # Check current base directory
            candidate = (self.base_dir / rel_part).resolve()
            if candidate.is_relative_to(self.base_dir) and candidate.is_file():
                return candidate

            # Check repo root data/artifacts fallback
            repo_candidate = (Path.cwd() / "data" / "artifacts" / rel_part).resolve()
            if repo_candidate.is_file():
                return repo_candidate

            # Check root /data/artifacts fallback
            root_candidate = Path("/data/artifacts") / rel_part
            if root_candidate.is_file():
                return root_candidate

            # If not yet created, return candidate under base_dir for write operations
            if candidate.is_relative_to(self.base_dir):
                return candidate

        # 3. Path traversal guard
        raise ValueError(f"Path traversal detected or invalid URI: {uri}")

    def put(self, user_id: str, content: bytes, ext: str) -> str:
        sha256 = hashlib.sha256(content).hexdigest()
        clean_ext = ext.lstrip(".").lower()
        prefix = sha256[:2]
        dest_dir = self.base_dir / user_id / prefix
        try:
            dest_dir.mkdir(parents=True, exist_ok=True)
        except PermissionError:
            # Fallback to local user cache if container volume path is locked
            fallback_dir = (
                Path.home() / ".cache" / "fidp" / "artifacts" / user_id / prefix
            ).resolve()
            fallback_dir.mkdir(parents=True, exist_ok=True)
            dest_dir = fallback_dir

        filename = f"{sha256}.{clean_ext}" if clean_ext else sha256
        file_path = dest_dir / filename

        if not file_path.exists():
            temp_path = (
                dest_dir / f".tmp_{filename}_{os.getpid()}_{hashlib.md5(content).hexdigest()[:6]}"
            )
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
