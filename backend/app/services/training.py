"""Baseline models on an explicit target. All fitting happens on the training split only."""
import platform
from typing import Literal

import numpy as np
import pandas as pd
import sklearn
from pydantic import BaseModel, ConfigDict, Field
from sklearn import metrics as m
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier, RandomForestRegressor
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression, Ridge
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

from backend.app.errors import AppError
from backend.app.services.manifest import canonical_hash

MODELS = {
    "classification": {"logistic_regression": LogisticRegression,
                       "decision_tree": DecisionTreeClassifier, "random_forest": RandomForestClassifier},
    "regression": {"ridge": Ridge, "decision_tree": DecisionTreeRegressor,
                   "random_forest": RandomForestRegressor},
}
PARAMS = {"logistic_regression": {"C", "max_iter"}, "ridge": {"alpha"},
          "decision_tree": {"max_depth", "min_samples_leaf"},
          "random_forest": {"max_depth", "min_samples_leaf", "n_estimators"}}


class ExperimentConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", protected_namespaces=())
    task: Literal["classification", "regression"]
    target: str
    features: list[str] = Field(min_length=1, max_length=200)
    model: str
    params: dict[str, float] = {}
    test_size: float = Field(0.25, ge=0.1, le=0.5)
    seed: int = Field(42, ge=0, le=2**32 - 1)
    allow_suspected_leakage: bool = False


def _fail(message: str) -> AppError:
    return AppError("INVALID_EXPERIMENT", message)


def _estimator(config: ExperimentConfig):
    cls = MODELS[config.task].get(config.model)
    if cls is None:
        raise _fail(f"Models for {config.task}: {', '.join(MODELS[config.task])}.")
    if set(config.params) - PARAMS[config.model]:
        raise _fail(f"Allowed parameters: {', '.join(sorted(PARAMS[config.model]))}.")
    params = {k: int(v) if k not in ("C", "alpha") and v.is_integer() else v
              for k, v in config.params.items()}
    if params.get("n_estimators", 1) > 500 or params.get("max_iter", 1) > 5000:
        raise _fail("n_estimators is limited to 500 and max_iter to 5000.")
    if config.model != "ridge":
        params["random_state"] = config.seed
    if config.model == "logistic_regression":
        params.setdefault("max_iter", 1000)
    return cls(**params)


def train(frame: pd.DataFrame, schema: list[dict], raw: dict) -> tuple[Pipeline, dict]:
    config = ExperimentConfig(**raw)
    types = {c["name"]: c["type"] for c in schema}
    unknown = [c for c in [config.target, *config.features] if c not in types]
    if unknown:
        raise _fail(f"Unknown columns: {', '.join(unknown)}.")
    if config.target in config.features:
        raise _fail("The target cannot also be a feature.")
    features = list(dict.fromkeys(config.features))
    warnings = []

    data = frame[features + [config.target]].apply(lambda c: c.map(str.strip))
    missing = int((data[config.target] == "").sum())
    data = data[data[config.target] != ""]
    duplicates = int(data.duplicated().sum())
    data = data.drop_duplicates().reset_index(drop=True)
    if missing:
        warnings.append(f"Dropped {missing} rows with no target.")
    if duplicates:  # identical rows on both sides of the split would inflate scores
        warnings.append(f"Dropped {duplicates} duplicate rows before splitting.")
    if len(data) < 20:
        raise _fail("At least 20 usable rows are needed.")

    y = data[config.target]
    if config.task == "classification":
        counts = y.value_counts()
        if not 2 <= len(counts) <= 50 or counts.min() < 2:
            raise _fail("Classification needs 2 to 50 classes with at least 2 rows each.")
    else:
        y = pd.to_numeric(y, errors="coerce")
        if not np.isfinite(y).all():
            raise _fail("A regression target must contain only finite numbers.")

    # A heuristic: it catches copies and relabelled copies of the target, not every leak.
    leaks = []
    for name in features:
        column = data[name]
        if config.task == "classification":
            if column.nunique() <= 50 and (data.groupby(name)[config.target].nunique() == 1).all():
                leaks.append(name)
        else:
            numbers = pd.to_numeric(column, errors="coerce")
            if numbers.std() > 0 and abs(numbers.corr(y)) > 0.999:
                leaks.append(name)
    if leaks:
        message = f"Features that predict the target perfectly: {', '.join(leaks)}."
        if not config.allow_suspected_leakage:
            raise AppError("SUSPECTED_LEAKAGE", message + " Remove them or set allow_suspected_leakage.")
        warnings.append(message)

    x = data[features].copy()
    transformers = []
    for i, name in enumerate(features):
        if types[name] in ("integer", "float"):
            x[name] = pd.to_numeric(x[name], errors="coerce").replace([np.inf, -np.inf], np.nan)
            step = Pipeline([("fill", SimpleImputer(strategy="median", keep_empty_features=True)),
                             ("scale", StandardScaler())])
            transformers.append((f"f{i}", step, [name]))
        elif x[name].head(2000).str.split().str.len().mean() >= 3 and x[name].nunique() > 0.2 * len(x):
            transformers.append((f"f{i}", TfidfVectorizer(max_features=5000), name))
        else:
            transformers.append((f"f{i}", OneHotEncoder(handle_unknown="infrequent_if_exist",
                                                         max_categories=50), [name]))

    stratify = y if config.task == "classification" else None
    try:
        x_train, x_test, y_train, y_test = train_test_split(
            x, y, test_size=config.test_size, random_state=config.seed, stratify=stratify)
    except ValueError as error:
        raise _fail(f"The data cannot be split this way: {error}")
    model = Pipeline([("features", ColumnTransformer(transformers)), ("model", _estimator(config))])
    try:
        model.fit(x_train, y_train)
        predicted = model.predict(x_test)
    except ValueError as error:
        raise _fail(f"Training failed: {error}")

    if config.task == "classification":
        labels = sorted(y.unique())
        precision, recall, f1, _ = m.precision_recall_fscore_support(
            y_test, predicted, labels=labels, average="macro", zero_division=0)
        probability = model.predict_proba(x_test)
        scores = {
            "accuracy": m.accuracy_score(y_test, predicted),
            "majority_baseline_accuracy": float((y_test == y_train.mode()[0]).mean()),
            "precision_macro": precision, "recall_macro": recall, "f1_macro": f1,
            "roc_auc": m.roc_auc_score(y_test, probability[:, 1]) if len(labels) == 2
            else m.roc_auc_score(y_test, probability, multi_class="ovr", labels=model.classes_),
            "labels": labels,
            "confusion_matrix": m.confusion_matrix(y_test, predicted, labels=labels).tolist()}
    else:
        scores = {"mae": m.mean_absolute_error(y_test, predicted),
                  "rmse": m.root_mean_squared_error(y_test, predicted),
                  "r2": m.r2_score(y_test, predicted),
                  "mean_baseline_mae": float((y_test - y_train.mean()).abs().mean())}
    scores = {k: v if isinstance(v, list) else round(float(v), 6) for k, v in scores.items()}
    if len(x_test) < 50:
        warnings.append("Fewer than 50 test rows: scores are very uncertain.")
    return model, {
        "metrics": scores, "warnings": warnings, "train_rows": len(x_train), "test_rows": len(x_test),
        "test_split_sha256": canonical_hash(pd.concat([x_test, y_test], axis=1).astype(str).values.tolist()),
        "runtime": {"python": platform.python_version(), "scikit_learn": sklearn.__version__,
                    "numpy": np.__version__, "pandas": pd.__version__}}


def compare_runs(runs: list) -> dict:
    """runs are stored Experiment records."""
    warnings = []
    for label, key in (("dataset version", lambda r: r.version_id), ("task", lambda r: r.config["task"]),
                       ("target", lambda r: r.config["target"]),
                       ("test rows", lambda r: r.result["test_split_sha256"])):
        if len({key(r) for r in runs}) > 1:
            warnings.append(f"Different {label}: scores are not directly comparable.")
    first = runs[0].result["metrics"]
    return {"warnings": warnings, "runs": [{
        "id": r.id, "version_id": r.version_id, "config": r.config, "metrics": r.result["metrics"],
        "difference_from_first": {k: round(v - first[k], 6) for k, v in r.result["metrics"].items()
                                  if k in first and isinstance(v, float)}} for r in runs]}
