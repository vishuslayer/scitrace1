import hashlib
import json
import platform

import numpy
import pandas

from backend.app.models import DatasetVersion, VersionRecord
from backend.app.services.preprocessing import PIPELINE_VERSION

MANIFEST_SCHEMA_VERSION = "1.0"


def canonical_hash(value) -> str:
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode()).hexdigest()


def runtime_info() -> dict:
    return {"python": platform.python_version(), "pandas": pandas.__version__,
            "numpy": numpy.__version__, "pipeline_version": PIPELINE_VERSION}


def build_record(version: DatasetVersion, profile: dict, job_id: str,
                 history: list, input_version: DatasetVersion | None) -> VersionRecord:
    manifest = {
        "manifest_schema_version": MANIFEST_SCHEMA_VERSION,
        "version_id": version.id, "dataset_id": version.dataset_id, "number": version.number,
        "parent_version_id": version.parent_version_id,
        "created_at": version.created_at.isoformat(), "job_id": job_id,
        "source": {"filename": version.source_filename, "sha256": version.source_sha256,
                   "artifact": version.raw_artifact},
        "output": {"sha256": version.processed_sha256 or version.source_sha256,
                   "artifact": version.processed_artifact or version.raw_artifact,
                   "size_bytes": version.size_bytes, "row_count": version.row_count,
                   "column_count": version.column_count, "schema": version.schema},
        "processing": {"input_version_id": input_version.id if input_version else None,
                       "config": version.config, "config_hash": canonical_hash(version.config),
                       "history": history},
        "runtime": runtime_info(),
    }
    return VersionRecord(version_id=version.id, profile=profile, manifest=manifest,
                         manifest_sha256=canonical_hash(manifest))
