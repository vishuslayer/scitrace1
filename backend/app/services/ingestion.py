"""The background job: validate a staged upload and publish it as a version."""

import logging
import traceback

import joblib

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError, OperationalError

from backend.app.config import get_settings
from backend.app.db import session_factory
from backend.app.errors import AppError
from backend.app.models import (Comparison, Dataset, DatasetVersion, Experiment, Job, Monitor, QualityRun, RuleSet,
                                new_id, now)
from backend.app.services.comparison import build_report
from backend.app.services.drift import Thresholds
from backend.app.services.manifest import build_record, runtime_info
from backend.app.services.monitoring import alert, drift_alerts
from backend.app.services.preprocessing import run_steps
from backend.app.services.profiling import profile_frame
from backend.app.services.quality import evaluate
from backend.app.services.tabular import load_frame
from backend.app.services.training import train
from backend.app.services.csv_validation import validate_csv
from backend.app.services.storage import LocalStorage, sha256_file
from core.hashing import generate_version_hash

log = logging.getLogger("scitrace.jobs")
MAX_ATTEMPTS = 3
# Failures that may succeed on a later attempt. Validation errors never do.
TRANSIENT = (OSError, OperationalError, IntegrityError)


def process_job(job_id: str) -> None:
    with session_factory()() as db:
        job = db.get(Job, job_id)
        if job is None or job.status in ("succeeded", "failed"):
            return
        job.status, job.progress = "running", 10
        job.attempts += 1
        job.started_at = now()
        db.commit()
        storage = LocalStorage(get_settings().artifact_root)
        try:
            HANDLERS[job.params.get("type", "upload")](db, job, storage)
        except AppError as error:
            _fail(db, job_id, storage, error.code, error.message, error.details)
        except Exception as error:
            log.error("job_id=%s processing failed: %s\n%s", job_id, type(error).__name__,
                      "".join(traceback.format_tb(error.__traceback__)))
            db.rollback()
            job = db.get(Job, job_id)
            if isinstance(error, TRANSIENT) and job.attempts < MAX_ATTEMPTS:
                job.status = "queued"
                db.commit()
                raise  # the queue schedules the retry
            _fail(db, job_id, storage, "PROCESSING_ERROR", "Processing failed. See server logs.")


def _fail(db, job_id, storage, code, message, details=None):
    db.rollback()
    job = db.get(Job, job_id)
    if details:
        message = f"{message} ({', '.join(f'{k}: {v}' for k, v in details.items())})"
    job.status, job.error_code, job.error_message, job.finished_at = "failed", code, message, now()
    alert(db, job, "job_failed", "critical", None, message, {"code": code})
    db.commit()
    if "staging_key" in job.params:
        storage.discard(job.params["staging_key"])


def _publish(db, job: Job, storage: LocalStorage) -> None:
    settings, params = get_settings(), job.params
    staged = storage.path(params["staging_key"])
    if staged.stat().st_size > settings.max_upload_bytes:
        raise AppError("FILE_TOO_LARGE", "The file exceeds the upload limit.")
    summary = validate_csv(staged, settings.max_rows, settings.max_columns,
                           params.get("delimiter"), params["encoding"])
    job.progress = 50
    db.commit()

    checksum = sha256_file(staged)
    size = staged.stat().st_size
    config = {"delimiter": summary.delimiter, "encoding": summary.encoding}
    identity = generate_version_hash(checksum.encode(), config)

    version = _existing(db, job.dataset_id, identity)
    if version is None:
        frame = load_frame(staged, summary.delimiter, summary.encoding)
        # Default parent: the latest uploaded (not derived) version.
        latest = db.scalar(select(DatasetVersion.id).where(
            DatasetVersion.dataset_id == job.dataset_id,
            DatasetVersion.processed_artifact.is_(None))
            .order_by(DatasetVersion.number.desc()).limit(1))
        version = _add_version(
            db, job, profile_frame(frame, summary.schema, size), [], None,
            parent_version_id=params.get("parent_version_id") or latest,
            identity_hash=identity,
            source_sha256=checksum,
            source_filename=params["filename"],
            raw_artifact=storage.publish(params["staging_key"], checksum),
            size_bytes=size,
            row_count=summary.row_count,
            column_count=summary.column_count,
            schema=summary.schema,
            config=config,
        )
        _run_quality(db, version, frame, job)
    if job.monitor_id:
        _monitor_compare(db, job, storage, version)
    _succeed(db, job, version.id)
    storage.discard(params["staging_key"])


def _existing(db, dataset_id, identity):
    # Row lock (PostgreSQL) so concurrent jobs get distinct, ordered numbers.
    db.execute(select(Dataset.id).where(Dataset.id == dataset_id).with_for_update())
    return db.scalar(select(DatasetVersion).where(
        DatasetVersion.dataset_id == dataset_id, DatasetVersion.identity_hash == identity))


def _add_version(db, job, profile, history, input_version, **fields):
    number = db.scalar(select(func.coalesce(func.max(DatasetVersion.number), 0))
                       .where(DatasetVersion.dataset_id == job.dataset_id)) + 1
    version = DatasetVersion(id=new_id(), dataset_id=job.dataset_id, number=number,
                             created_at=now(), **fields)
    db.add(version)
    db.flush()
    db.add(build_record(version, profile, job.id, history, input_version))
    return version


def _succeed(db, job, version_id):
    job.version_id, job.status, job.progress, job.finished_at = version_id, "succeeded", 100, now()
    db.commit()


def _monitor_compare(db, job, storage, version):
    monitor = db.get(Monitor, job.monitor_id)
    baseline = db.get(DatasetVersion, monitor.reference_version_id)
    rules = db.get(RuleSet, job.dataset_id)
    report = build_report(baseline, version, _load_version(storage, baseline),
                          _load_version(storage, version), rules.rules if rules else [],
                          Thresholds(**monitor.thresholds))
    db.add(Comparison(id=job.id, dataset_id=job.dataset_id, baseline_id=baseline.id,
                      current_id=version.id, report=report))
    drift_alerts(db, job, version.id, report)


def _run_quality(db, version, frame, job):
    rule_set = db.get(RuleSet, version.dataset_id)
    rules = rule_set.rules if rule_set else []
    status, results = evaluate(frame, rules)
    db.execute(select(Dataset.id).where(Dataset.id == version.dataset_id).with_for_update())
    sequence = db.scalar(select(func.coalesce(func.max(QualityRun.sequence), 0))
                         .where(QualityRun.version_id == version.id)) + 1
    db.add(QualityRun(version_id=version.id, sequence=sequence, status=status,
                      rules=rules, results=results))
    for r in results:
        if not r["passed"] and r["severity"] == "critical":
            alert(db, job, "quality", "critical", r["rule"], r["explanation"], r, version.id)


def data_artifact(version) -> tuple[str, str]:
    """The file holding this version's data, and its expected checksum."""
    if version.processed_artifact:
        return version.processed_artifact, version.processed_sha256
    return version.raw_artifact, version.source_sha256


def _load_version(storage, version):
    key, checksum = data_artifact(version)
    path = storage.path(key)
    if not path.is_file() or sha256_file(path) != checksum:
        raise AppError("ARTIFACT_CORRUPT", "The stored file is missing or has changed.", 500)
    if version.processed_artifact:
        return load_frame(path)
    return load_frame(path, version.config["delimiter"], version.config["encoding"])


def _evaluate(db, job, storage):
    version = db.get(DatasetVersion, job.params["version_id"])
    _run_quality(db, version, _load_version(storage, version), job)
    _succeed(db, job, version.id)


def _preprocess(db, job, storage):
    settings = get_settings()
    source = db.get(DatasetVersion, job.params["version_id"])
    input_sha = data_artifact(source)[1]
    config = {"steps": job.params["steps"], "input_sha256": input_sha,
              "runtime": runtime_info()}
    identity = generate_version_hash(input_sha.encode(), config)
    version = _existing(db, job.dataset_id, identity)
    if version is None:
        frame, history = run_steps(_load_version(storage, source), config["steps"],
                                   settings.max_columns)
        key, staged = storage.new_staging_path()
        try:
            frame.to_csv(staged, index=False, lineterminator="\n", encoding="utf-8")
            summary = validate_csv(staged, settings.max_rows, settings.max_columns, ",")
            checksum, size = sha256_file(staged), staged.stat().st_size
            version = _add_version(
                db, job, profile_frame(frame, summary.schema, size), history, source,
                parent_version_id=source.id,
                identity_hash=identity,
                source_sha256=source.source_sha256,
                source_filename=source.source_filename,
                raw_artifact=source.raw_artifact,
                processed_artifact=storage.publish(key, checksum, "processed"),
                processed_sha256=checksum,
                size_bytes=size,
                row_count=summary.row_count,
                column_count=summary.column_count,
                schema=summary.schema,
                config=config,
            )
            _run_quality(db, version, frame, job)
        finally:
            storage.discard(key)
    _succeed(db, job, version.id)


def _compare(db, job, storage):
    baseline = db.get(DatasetVersion, job.params["baseline_id"])
    current = db.get(DatasetVersion, job.params["version_id"])
    rule_set = db.get(RuleSet, job.dataset_id)
    report = build_report(baseline, current, _load_version(storage, baseline),
                          _load_version(storage, current), rule_set.rules if rule_set else [],
                          Thresholds(**job.params["thresholds"]))
    db.add(Comparison(id=job.id, dataset_id=job.dataset_id, baseline_id=baseline.id,
                      current_id=current.id, report=report))
    _succeed(db, job, current.id)


def _train(db, job, storage):
    version = db.get(DatasetVersion, job.params["version_id"])
    model, result = train(_load_version(storage, version), version.schema, job.params["config"])
    key, staged = storage.new_staging_path()
    try:
        joblib.dump(model, staged)
        checksum = sha256_file(staged)
        artifact = storage.publish(key, checksum, "models", "joblib")
    finally:
        storage.discard(key)
    original = job.params.get("reproduces_id")
    if original:
        before = db.get(Experiment, original).result
        result["reproduction_matches"] = all(
            before[k] == result[k] for k in ("metrics", "test_split_sha256"))
    db.add(Experiment(id=job.id, dataset_id=job.dataset_id, version_id=version.id,
                      config=job.params["config"], result=result, artifact=artifact,
                      artifact_sha256=checksum, reproduces_id=original))
    _succeed(db, job, version.id)


HANDLERS = {"train": _train, "upload": _publish, "evaluate": _evaluate, "preprocess": _preprocess,
            "compare": _compare}
