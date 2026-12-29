"""Artifact storage. Callers use relative keys, so an object-store backend can replace this."""

import hashlib
import logging
import os
import shutil
import uuid
from pathlib import Path
from typing import BinaryIO

from backend.app.errors import AppError

CHUNK = 1024 * 1024
log = logging.getLogger("scitrace.storage")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK):
            digest.update(chunk)
    return digest.hexdigest()


class LocalStorage:
    def __init__(self, root: Path):
        self.root = root

    def path(self, key: str) -> Path:
        target = (self.root / key).resolve()
        if not target.is_relative_to(self.root):
            raise ValueError("Artifact key escapes the storage root")
        return target

    def stage(self, stream: BinaryIO, max_bytes: int) -> str:
        key = f"staging/{uuid.uuid4().hex}"
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        size = 0
        try:
            with open(target, "xb") as out:
                while chunk := stream.read(CHUNK):
                    size += len(chunk)
                    if size > max_bytes:
                        raise AppError("FILE_TOO_LARGE", "The file exceeds the upload limit.", 413)
                    out.write(chunk)
        except BaseException:
            target.unlink(missing_ok=True)
            raise
        return key

    def new_staging_path(self) -> tuple[str, Path]:
        key = f"staging/{uuid.uuid4().hex}"
        target = self.path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        return key, target

    def publish(self, staging_key: str, checksum: str, area: str = "raw", suffix: str = "csv") -> str:
        """Copy to a content-addressed, read-only location. Existing files are never replaced."""
        key = f"{area}/{checksum[:2]}/{checksum}.{suffix}"
        target = self.path(key)
        if not target.exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{uuid.uuid4().hex}.tmp")
            shutil.copyfile(self.path(staging_key), temporary)
            os.chmod(temporary, 0o444)
            os.replace(temporary, target)
        if sha256_file(target) != checksum:
            raise AppError("ARTIFACT_CORRUPT", "A stored artifact failed its integrity check.", 500)
        return key

    def discard(self, staging_key: str) -> None:
        try:
            self.path(staging_key).unlink(missing_ok=True)
        except OSError:  # cleanup must never change a job's outcome
            log.warning("could not remove staged file %s", staging_key)
