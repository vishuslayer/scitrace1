from pathlib import PurePosixPath

from fastapi import APIRouter, Body, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app import queue, schemas
from backend.app.auth import authenticate
from backend.app.config import get_settings
from backend.app.db import get_db
from backend.app.errors import AppError
from backend.app.models import (Approval, Comparison, Dataset, DatasetVersion, Experiment, Job, Project,
                                QualityRun, RuleSet, VersionRecord, now)
from backend.app.services.drift import Thresholds
from backend.app.services.training import ExperimentConfig, compare_runs
from backend.app.services.lineage import build_graph
from backend.app.services.report import to_markdown
from backend.app.services.ingestion import data_artifact
from backend.app.services.preprocessing import Step
from backend.app.services.quality import Rule
from backend.app.services.storage import LocalStorage, sha256_file

router = APIRouter(prefix="/api/v1", dependencies=[Depends(authenticate)])
Limit = Query(50, ge=1, le=200)
Offset = Query(0, ge=0)


def _not_found(kind: str) -> AppError:
    return AppError("NOT_FOUND", f"{kind} not found.", 404)


def _project(db: Session, project_id: str) -> Project:
    project = db.get(Project, project_id)
    # Someone else's project looks exactly like a missing one.
    if project is None or project.archived_at or project.owner_id != db.info["user_id"]:
        raise _not_found("Project")
    return project


def _dataset(db: Session, dataset_id: str) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None:
        raise _not_found("Dataset")
    _project(db, dataset.project_id)
    return dataset


def _version(db: Session, version_id: str) -> DatasetVersion:
    version = db.get(DatasetVersion, version_id)
    if version is None:
        raise _not_found("Version")
    _dataset(db, version.dataset_id)
    return version


def _save(db: Session, record):
    db.add(record)
    db.commit()
    return record


@router.post("/projects", response_model=schemas.ProjectOut, status_code=201)
def create_project(body: schemas.NamedCreate, db: Session = Depends(get_db)):
    return _save(db, Project(**body.model_dump(), owner_id=db.info["user_id"]))


@router.get("/projects", response_model=list[schemas.ProjectOut])
def list_projects(limit: int = Limit, offset: int = Offset, db: Session = Depends(get_db)):
    return db.scalars(select(Project).where(Project.archived_at.is_(None),
                                        Project.owner_id == db.info["user_id"])
                      .order_by(Project.created_at, Project.id).limit(limit).offset(offset)).all()


@router.get("/projects/{project_id}", response_model=schemas.ProjectOut)
def get_project(project_id: str, db: Session = Depends(get_db)):
    return _project(db, project_id)


@router.patch("/projects/{project_id}", response_model=schemas.ProjectOut)
def update_project(project_id: str, body: schemas.ProjectUpdate, db: Session = Depends(get_db)):
    project = _project(db, project_id)
    for field, value in body.model_dump(exclude_none=True).items():
        setattr(project, field, value)
    return _save(db, project)


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str, db: Session = Depends(get_db)):
    """Archive: the project is hidden, but versions and artifacts are preserved."""
    _project(db, project_id).archived_at = now()
    db.commit()
    return Response(status_code=204)


@router.post("/projects/{project_id}/datasets", response_model=schemas.DatasetOut, status_code=201)
def create_dataset(project_id: str, body: schemas.NamedCreate, db: Session = Depends(get_db)):
    _project(db, project_id)
    return _save(db, Dataset(project_id=project_id, **body.model_dump()))


@router.get("/projects/{project_id}/datasets", response_model=list[schemas.DatasetOut])
def list_datasets(project_id: str, limit: int = Limit, offset: int = Offset,
                  db: Session = Depends(get_db)):
    _project(db, project_id)
    return db.scalars(select(Dataset).where(Dataset.project_id == project_id)
                      .order_by(Dataset.created_at, Dataset.id).limit(limit).offset(offset)).all()


@router.get("/datasets/{dataset_id}", response_model=schemas.DatasetOut)
def get_dataset(dataset_id: str, db: Session = Depends(get_db)):
    return _dataset(db, dataset_id)


@router.post("/datasets/{dataset_id}/uploads", response_model=schemas.JobOut, status_code=202)
def upload(dataset_id: str, file: UploadFile = File(...), delimiter: str | None = Form(None),
           encoding: str = Form("utf-8"), parent_version_id: str | None = Form(None),
           db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    # Keep only the base name, and only as metadata; it is never used as a path.
    filename = PurePosixPath((file.filename or "").replace("\\", "/")).name[-255:]
    if not filename.lower().endswith(".csv"):
        raise AppError("UNSUPPORTED_FILE_TYPE", "Only .csv files are supported.", 415)
    if parent_version_id and _version(db, parent_version_id).dataset_id != dataset_id:
        raise AppError("INVALID_PARENT", "The parent version belongs to another dataset.")
    settings = get_settings()
    storage = LocalStorage(settings.artifact_root)
    key = storage.stage(file.file, settings.max_upload_bytes)
    job = _save(db, Job(dataset_id=dataset_id, params={
        "staging_key": key, "filename": filename, "delimiter": delimiter or None,
        "encoding": encoding, "parent_version_id": parent_version_id or None}))
    return _enqueue(db, job)


def _enqueue(db: Session, job: Job) -> Job:
    try:
        queue.enqueue(job.id)
    except Exception:
        job.status, job.error_code, job.finished_at = "failed", "QUEUE_UNAVAILABLE", now()
        job.error_message = "The job queue is unavailable. Try again later."
        db.commit()
        if "staging_key" in job.params:
            LocalStorage(get_settings().artifact_root).discard(job.params["staging_key"])
        raise AppError("QUEUE_UNAVAILABLE", job.error_message, 503, {"job_id": job.id})
    db.refresh(job)
    return job


@router.get("/datasets/{dataset_id}/versions", response_model=list[schemas.VersionOut])
def list_versions(dataset_id: str, limit: int = Limit, offset: int = Offset,
                  db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    return db.scalars(select(DatasetVersion).where(DatasetVersion.dataset_id == dataset_id)
                      .order_by(DatasetVersion.number).limit(limit).offset(offset)).all()


@router.get("/versions/{version_id}", response_model=schemas.VersionOut)
def get_version(version_id: str, db: Session = Depends(get_db)):
    return _version(db, version_id)


@router.get("/versions/{version_id}/download")
def download(version_id: str, db: Session = Depends(get_db)):
    version = _version(db, version_id)
    key, checksum = data_artifact(version)
    path = LocalStorage(get_settings().artifact_root).path(key)
    if not path.is_file() or sha256_file(path) != checksum:
        raise AppError("ARTIFACT_CORRUPT", "The stored file is missing or has changed.", 500)
    return FileResponse(path, media_type="text/csv", filename=version.source_filename)


def _record(db: Session, version_id: str) -> VersionRecord:
    _version(db, version_id)
    record = db.get(VersionRecord, version_id)
    if record is None:
        raise AppError("NOT_PROFILED", "This version was created before profiling existed.", 404)
    return record


@router.get("/versions/{version_id}/profile")
def get_profile(version_id: str, db: Session = Depends(get_db)):
    return _record(db, version_id).profile


@router.get("/versions/{version_id}/manifest")
def get_manifest(version_id: str, db: Session = Depends(get_db)):
    record = _record(db, version_id)
    return {"manifest": record.manifest, "manifest_sha256": record.manifest_sha256}


@router.put("/datasets/{dataset_id}/rules", response_model=list[Rule])
def set_rules(dataset_id: str, rules: list[Rule] = Body(..., max_length=200),
              db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    if len({r.name for r in rules}) != len(rules):
        raise AppError("DUPLICATE_RULE_NAME", "Rule names must be unique.")
    record = db.get(RuleSet, dataset_id) or RuleSet(dataset_id=dataset_id)
    record.rules = [r.model_dump() for r in rules]
    _save(db, record)
    return rules


@router.get("/datasets/{dataset_id}/rules", response_model=list[Rule])
def get_rules(dataset_id: str, db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    record = db.get(RuleSet, dataset_id)
    return record.rules if record else []


def _new_job(db: Session, version: DatasetVersion, **params) -> Job:
    params["version_id"] = version.id
    return _enqueue(db, _save(db, Job(dataset_id=version.dataset_id, params=params)))


@router.post("/versions/{version_id}/quality", response_model=schemas.JobOut, status_code=202)
def run_quality(version_id: str, db: Session = Depends(get_db)):
    return _new_job(db, _version(db, version_id), type="evaluate")


def _runs(db: Session, version_id: str) -> list[QualityRun]:
    return db.scalars(select(QualityRun).where(QualityRun.version_id == version_id)
                      .order_by(QualityRun.sequence.desc()).limit(50)).all()


@router.get("/versions/{version_id}/quality", response_model=schemas.QualityOut)
def get_quality(version_id: str, db: Session = Depends(get_db)):
    _version(db, version_id)
    approval = db.get(Approval, version_id)
    return {"approved": approval is not None, "runs": _runs(db, version_id)}


@router.post("/versions/{version_id}/approve", status_code=200)
def approve(version_id: str, db: Session = Depends(get_db)):
    version = _version(db, version_id)
    existing = db.get(Approval, version_id)
    if existing:
        return {"approved": True, "quality_run_id": existing.quality_run_id}
    runs = _runs(db, version_id)
    rule_set = db.get(RuleSet, version.dataset_id)
    rules = rule_set.rules if rule_set else []
    if not rules or not runs or runs[0].rules != rules:
        raise AppError("QUALITY_CHECK_REQUIRED",
                       "Define rules and run quality checks on this version first.", 409)
    if runs[0].status == "failed":
        raise AppError("QUALITY_GATE_FAILED", "A critical quality rule failed.", 409)
    _save(db, Approval(version_id=version_id, quality_run_id=runs[0].id))
    return {"approved": True, "quality_run_id": runs[0].id}


@router.post("/versions/{version_id}/preprocess", response_model=schemas.JobOut, status_code=202)
def preprocess(version_id: str, steps: list[Step] = Body(..., min_length=1, max_length=50),
               db: Session = Depends(get_db)):
    return _new_job(db, _version(db, version_id), type="preprocess",
                    steps=[s.model_dump() for s in steps])


@router.post("/versions/{version_id}/compare", response_model=schemas.JobOut, status_code=202)
def compare(version_id: str, body: schemas.CompareRequest, db: Session = Depends(get_db)):
    """Compare this (current) version with a reference. The job id is also the report id."""
    version = _version(db, version_id)
    if _version(db, body.reference_version_id).dataset_id != version.dataset_id:
        raise AppError("INVALID_COMPARISON", "Both versions must belong to the same dataset.")
    return _new_job(db, version, type="compare", baseline_id=body.reference_version_id,
                    thresholds=body.thresholds.model_dump())


def _comparison(db: Session, comparison_id: str) -> Comparison:
    record = db.get(Comparison, comparison_id)
    if record is None:
        raise _not_found("Comparison")
    _dataset(db, record.dataset_id)
    return record


@router.get("/versions/{version_id}/comparisons", response_model=list[schemas.ComparisonOut])
def list_comparisons(version_id: str, limit: int = Limit, offset: int = Offset,
                     db: Session = Depends(get_db)):
    _version(db, version_id)
    return db.scalars(select(Comparison).where(Comparison.current_id == version_id)
                      .order_by(Comparison.created_at.desc(), Comparison.id)
                      .limit(limit).offset(offset)).all()


@router.get("/comparisons/{comparison_id}", response_model=schemas.ComparisonOut)
def get_comparison(comparison_id: str, db: Session = Depends(get_db)):
    return _comparison(db, comparison_id)


@router.get("/comparisons/{comparison_id}/export")
def export_comparison(comparison_id: str, db: Session = Depends(get_db)):
    record = _comparison(db, comparison_id)
    return Response(
        to_markdown(record.id, record.created_at.isoformat(), record.report),
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="comparison-{record.id}.md"'})


@router.get("/jobs/{job_id}", response_model=schemas.JobOut)
def get_job(job_id: str, db: Session = Depends(get_db)):
    job = db.get(Job, job_id)
    if job is None:
        raise _not_found("Job")
    _dataset(db, job.dataset_id)
    return job


@router.get("/datasets/{dataset_id}/lineage")
def lineage(dataset_id: str, focus: str | None = None, db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    if focus and _version(db, focus).dataset_id != dataset_id:
        raise _not_found("Version")
    return build_graph(db, dataset_id, focus)


@router.get("/comparisons/{comparison_id}/feature")
def feature_evidence(comparison_id: str, column: str, db: Session = Depends(get_db)):
    record = _comparison(db, comparison_id)
    feature = next((f for f in record.report["features"] if f["column"] == column), None)
    if feature is None:
        raise _not_found("Feature")
    sides = {}
    for side, version_id in (("baseline", record.baseline_id), ("current", record.current_id)):
        stored = db.get(VersionRecord, version_id)
        runs = _runs(db, version_id)
        sides[side] = {
            "version_id": version_id, "number": db.get(DatasetVersion, version_id).number,
            "profile": next((c for c in stored.profile["columns"] if c["name"] == column), None)
            if stored else None,
            "rules": [r for r in runs[0].results if r["column"] == column] if runs else []}
    used = db.scalars(select(Experiment).where(
        Experiment.version_id.in_([record.baseline_id, record.current_id]))
        .order_by(Experiment.created_at)).all()
    return {"feature": feature, **sides, "experiments": [
        {"id": e.id, "version_id": e.version_id, "model": e.config["model"]}
        for e in used if column == e.config["target"] or column in e.config["features"]]}


def _experiment(db: Session, experiment_id: str) -> Experiment:
    record = db.get(Experiment, experiment_id)
    if record is None:
        raise _not_found("Experiment")
    _dataset(db, record.dataset_id)
    return record


@router.post("/versions/{version_id}/experiments", response_model=schemas.JobOut, status_code=202)
def run_experiment(version_id: str, config: ExperimentConfig, db: Session = Depends(get_db)):
    """The job id is also the experiment id."""
    return _new_job(db, _version(db, version_id), type="train", config=config.model_dump())


@router.get("/datasets/{dataset_id}/experiments", response_model=list[schemas.ExperimentOut])
def list_experiments(dataset_id: str, limit: int = Limit, offset: int = Offset,
                     db: Session = Depends(get_db)):
    _dataset(db, dataset_id)
    return db.scalars(select(Experiment).where(Experiment.dataset_id == dataset_id)
                      .order_by(Experiment.created_at, Experiment.id).limit(limit).offset(offset)).all()


@router.get("/experiments/compare")
def compare_experiments(ids: list[str] = Query(..., min_length=2, max_length=10),
                        db: Session = Depends(get_db)):
    return compare_runs([_experiment(db, i) for i in ids])


@router.get("/experiments/{experiment_id}", response_model=schemas.ExperimentOut)
def get_experiment(experiment_id: str, db: Session = Depends(get_db)):
    return _experiment(db, experiment_id)


@router.post("/experiments/{experiment_id}/reproduce", response_model=schemas.JobOut, status_code=202)
def reproduce(experiment_id: str, db: Session = Depends(get_db)):
    original = _experiment(db, experiment_id)
    return _new_job(db, _version(db, original.version_id), type="train",
                    config=original.config, reproduces_id=original.id)


@router.get("/experiments/{experiment_id}/model")
def download_model(experiment_id: str, db: Session = Depends(get_db)):
    record = _experiment(db, experiment_id)
    path = LocalStorage(get_settings().artifact_root).path(record.artifact)
    if not path.is_file() or sha256_file(path) != record.artifact_sha256:
        raise AppError("ARTIFACT_CORRUPT", "The stored model is missing or has changed.", 500)
    return FileResponse(path, filename=f"model-{record.id}.joblib")
