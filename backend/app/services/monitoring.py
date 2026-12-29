"""Scheduled batch monitoring: claim files from an inbox, then process them as upload jobs."""
import logging
import os
import uuid
from datetime import timedelta

from sqlalchemy import select

from backend.app.config import get_settings
from backend.app.models import Alert, Job, Monitor, now
from backend.app.services.storage import LocalStorage

log = logging.getLogger("scitrace.monitor")
STUCK_AFTER = timedelta(minutes=20)  # longer than the 15 minute job timeout


def inbox(monitor_id: str):
    path = get_settings().artifact_root / "inbox" / monitor_id
    path.mkdir(parents=True, exist_ok=True)
    return path


def alert(db, job, kind, severity, subject, message, evidence, version_id=None, comparison_id=None):
    db.add(Alert(dataset_id=job.dataset_id, job_id=job.id, monitor_id=job.monitor_id,
                 version_id=version_id, comparison_id=comparison_id, kind=kind, severity=severity,
                 subject=subject, message=message, evidence=evidence))


def drift_alerts(db, job, version_id, report):
    changes = report["schema_changes"]
    if any(changes.values()):
        alert(db, job, "schema_change", "critical" if changes["removed"] else "warning", None,
              "The batch schema differs from the reference.", changes, version_id, job.id)
    for f in report["features"]:
        exceeded = [t for t in f["tests"] if t["severity"] == "significant"]
        if exceeded:
            alert(db, job, "drift", "warning", f["column"], f"Distribution drift in {f['column']}.",
                  {"tests": exceeded, "baseline_sample": f["baseline_sample"],
                   "current_sample": f["current_sample"]}, version_id, job.id)


def tick(db, enqueue) -> list[str]:
    """One scheduler pass. Returns the ids of the jobs it queued."""
    for job in db.scalars(select(Job).where(Job.status == "running",
                                            Job.started_at < now() - STUCK_AFTER)):
        job.status, job.error_code, job.finished_at = "failed", "WORKER_LOST", now()
        job.error_message = "The worker stopped before finishing this job."
        alert(db, job, "job_failed", "critical", None, job.error_message, {"code": "WORKER_LOST"})
    db.commit()

    settings, queued = get_settings(), []
    storage = LocalStorage(settings.artifact_root)
    due = db.scalars(select(Monitor).where(Monitor.active, Monitor.next_run_at <= now())
                     .with_for_update(skip_locked=True)).all()
    for monitor in due:
        monitor.last_run_at = now()
        monitor.next_run_at = now() + timedelta(minutes=monitor.interval_minutes)
        files = [p for p in sorted(inbox(monitor.id).glob("*.csv"))
                 if p.is_file() and not p.is_symlink()][:20]
        for path in files:
            key = f"staging/{uuid.uuid4().hex}"
            storage.path(key).parent.mkdir(parents=True, exist_ok=True)
            os.replace(path, storage.path(key))  # claiming the file is atomic
            job = Job(dataset_id=monitor.dataset_id, monitor_id=monitor.id, params={
                "staging_key": key, "filename": path.name[-255:], "encoding": "utf-8",
                "max_bytes": settings.max_upload_bytes})
            db.add(job)
            db.flush()
            queued.append(job.id)
    db.commit()
    for job_id in queued:
        try:
            enqueue(job_id)
        except Exception:
            log.error("job_id=%s could not be queued", job_id)
            job = db.get(Job, job_id)
            job.status, job.error_code, job.finished_at = "failed", "QUEUE_UNAVAILABLE", now()
            job.error_message = "The job queue is unavailable."
            alert(db, job, "job_failed", "critical", None, job.error_message, {})
            db.commit()
    return queued
