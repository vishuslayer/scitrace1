import os
import uuid

from fastapi import APIRouter, Depends, File, UploadFile
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.api.routes import Limit, Offset, _dataset, _not_found, _version
from backend.app.auth import authenticate
from backend.app.config import get_settings
from backend.app.db import get_db
from backend.app.errors import AppError
from backend.app.models import Alert, Dataset, Job, Monitor, Project, now
from backend.app.services.drift import Thresholds
from backend.app.services.monitoring import inbox
from backend.app.services.storage import LocalStorage

router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticate)])


class MonitorConfig(BaseModel):
    reference_version_id: str
    interval_minutes: int = Field(60, ge=1, le=10080)
    active: bool = True
    thresholds: Thresholds = Field(default_factory=Thresholds)


def _view(m: Monitor) -> dict:
    return {c: getattr(m, c) for c in ("id", "dataset_id", "reference_version_id", "interval_minutes",
                                       "active", "thresholds", "last_run_at", "next_run_at")}


def _monitor(db, monitor_id) -> Monitor:
    monitor = db.get(Monitor, monitor_id)
    if monitor is None:
        raise _not_found("Monitor")
    _dataset(db, monitor.dataset_id)
    return monitor


@router.put("/datasets/{dataset_id}/monitor")
def configure(dataset_id: str, body: MonitorConfig, db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    if _version(db, body.reference_version_id).dataset_id != dataset_id:
        raise AppError("INVALID_REFERENCE", "The reference belongs to another dataset.")
    monitor = (db.scalar(select(Monitor).where(Monitor.dataset_id == dataset_id))
               or Monitor(dataset_id=dataset_id))
    for key, value in body.model_dump().items():
        setattr(monitor, key, value)
    monitor.next_run_at = now()
    db.add(monitor)
    db.commit()
    return _view(monitor)


@router.get("/datasets/{dataset_id}/monitor")
def dataset_monitor(dataset_id: str, db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    monitor = db.scalar(select(Monitor).where(Monitor.dataset_id == dataset_id))
    return get_monitor(monitor.id, 50, 0, db) if monitor else None


@router.get("/monitors/{monitor_id}")
def get_monitor(monitor_id: str, limit: int = Limit, offset: int = Offset,
                db: Session = Depends(get_db)):
    monitor = _monitor(db, monitor_id)
    jobs = db.scalars(select(Job).where(Job.monitor_id == monitor.id)
                      .order_by(Job.created_at.desc()).limit(limit).offset(offset))
    return {**_view(monitor), "history": [
        {"job_id": j.id, "filename": j.params["filename"], "status": j.status,
         "version_id": j.version_id, "error_code": j.error_code, "created_at": j.created_at}
        for j in jobs]}


@router.post("/monitors/{monitor_id}/batches", status_code=202)
def add_batch(monitor_id: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """Hold a batch until the next scheduled run."""
    monitor = _monitor(db, monitor_id)
    if not (file.filename or "").lower().endswith(".csv"):
        raise AppError("UNSUPPORTED_FILE_TYPE", "Only .csv files are supported.", 415)
    settings = get_settings()
    storage = LocalStorage(settings.artifact_root)
    key = storage.stage(file.file, settings.max_upload_bytes)
    name = f"{now():%Y%m%dT%H%M%S%f}-{uuid.uuid4().hex[:8]}.csv"
    os.replace(storage.path(key), inbox(monitor.id) / name)
    return {"queued_as": name, "next_run_at": monitor.next_run_at}


def _owned_alerts(db):
    return (select(Alert).join(Dataset, Dataset.id == Alert.dataset_id)
            .join(Project, Project.id == Dataset.project_id)
            .where(Project.owner_id == db.info["user_id"], Project.archived_at.is_(None)))


def _alert_view(a: Alert) -> dict:
    return {c.name: getattr(a, c.name) for c in Alert.__table__.columns}


@router.get("/alerts")
def list_alerts(unacknowledged: bool = False, limit: int = Limit, offset: int = Offset,
                db: Session = Depends(get_db)):
    query = _owned_alerts(db)
    if unacknowledged:
        query = query.where(Alert.acknowledged_at.is_(None))
    return [_alert_view(a) for a in db.scalars(
        query.order_by(Alert.created_at.desc(), Alert.id).limit(limit).offset(offset))]


@router.patch("/alerts/{alert_id}")
def acknowledge(alert_id: str, db: Session = Depends(get_db)):
    record = db.scalar(_owned_alerts(db).where(Alert.id == alert_id))
    if record is None:
        raise _not_found("Alert")
    record.acknowledged_at = record.acknowledged_at or now()
    db.commit()
    return _alert_view(record)
