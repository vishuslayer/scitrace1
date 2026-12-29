from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from backend.app.services.drift import Thresholds

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Description = Annotated[str, StringConstraints(max_length=5000)]


class Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class NamedCreate(BaseModel):
    name: Name
    description: Description = ""


class ProjectUpdate(BaseModel):
    name: Name | None = None
    description: Description | None = None


class ProjectOut(Out):
    id: str
    name: str
    description: str
    created_at: datetime


class DatasetOut(ProjectOut):
    project_id: str


class VersionOut(Out):
    id: str
    dataset_id: str
    parent_version_id: str | None
    number: int
    status: str
    source_sha256: str
    source_filename: str
    raw_artifact: str
    processed_artifact: str | None
    processed_sha256: str | None
    size_bytes: int
    row_count: int
    column_count: int
    # "schema" clashes with a BaseModel attribute, hence the alias.
    schema_: list[dict] = Field(validation_alias="schema", serialization_alias="schema")
    config: dict
    created_at: datetime


class JobOut(Out):
    id: str
    dataset_id: str
    status: str
    progress: int
    attempts: int
    version_id: str | None
    error_code: str | None
    error_message: str | None
    created_at: datetime
    finished_at: datetime | None


class QualityRunOut(Out):
    id: str
    sequence: int
    status: str
    results: list[dict]
    created_at: datetime


class QualityOut(BaseModel):
    approved: bool
    runs: list[QualityRunOut]


class CompareRequest(BaseModel):
    reference_version_id: str
    thresholds: Thresholds = Field(default_factory=Thresholds)


class ComparisonOut(Out):
    id: str
    dataset_id: str
    baseline_id: str
    current_id: str
    report: dict
    created_at: datetime


class ExperimentOut(Out):
    id: str
    version_id: str
    config: dict
    result: dict
    artifact: str
    artifact_sha256: str
    reproduces_id: str | None
    created_at: datetime
