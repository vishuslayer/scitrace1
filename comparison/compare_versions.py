import json
from pathlib import Path
from metrics.drift import compute_drift


VERSIONS_DIR = Path("data/versions")


def load_json(path: Path) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_metrics(version_id: str) -> dict:
    metrics_path = VERSIONS_DIR / version_id / "metrics.json"
    return load_json(metrics_path)


def load_config(version_id: str) -> dict:
    config_path = VERSIONS_DIR / version_id / "config_snapshot.json"
    return load_json(config_path)


def compare_nested_dicts(dict_a: dict, dict_b: dict) -> dict:
    """
    Compare nested dictionaries recursively.
    """
    diff = {}

    all_keys = set(dict_a.keys()).union(dict_b.keys())

    for key in all_keys:
        val_a = dict_a.get(key)
        val_b = dict_b.get(key)

        if isinstance(val_a, dict) and isinstance(val_b, dict):
            nested_diff = compare_nested_dicts(val_a, val_b)
            if nested_diff:
                diff[key] = nested_diff
        else:
            if val_a != val_b:
                diff[key] = {
                    "old": val_a,
                    "new": val_b
                }

    return diff


def compare_versions(version_a: str, version_b: str) -> dict:
    """
    Compare two dataset versions.
    """

    metrics_a = load_metrics(version_a)
    metrics_b = load_metrics(version_b)

    config_a = load_config(version_a)
    config_b = load_config(version_b)

    metrics_diff = compare_nested_dicts(metrics_a, metrics_b)
    config_diff = compare_nested_dicts(config_a, config_b)

    drift = compute_drift(metrics_a, metrics_b)

    return {
        "version_a": version_a,
        "version_b": version_b,
        "metrics_diff": metrics_diff,
        "config_diff": config_diff,
        "drift_analysis": drift
    }
