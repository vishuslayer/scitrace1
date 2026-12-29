import os
import json
from metrics.metrics_builder import build_full_metrics


def store_version(version_id: str, dataset_text: str, config: dict):
    """
    Store dataset version with metadata, full metrics and config snapshot.
    """

    base_path = os.path.join("data", "versions", version_id)
    os.makedirs(base_path, exist_ok=True)

    # 1️⃣ Save dataset
    dataset_path = os.path.join(base_path, "dataset.txt")
    with open(dataset_path, "w", encoding="utf-8") as f:
        f.write(dataset_text)

    # 2️⃣ Save config snapshot
    config_path = os.path.join(base_path, "config_snapshot.json")
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=4)

    # 3️⃣ Compute FULL metrics profile
    metrics = build_full_metrics(dataset_text)

    metrics_path = os.path.join(base_path, "metrics.json")
    with open(metrics_path, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=4)

    # 4️⃣ Save metadata
    metadata = {
        "version_id": version_id,
        "config_used": config.get("name", "unknown")
    }

    metadata_path = os.path.join(base_path, "metadata.json")
    with open(metadata_path, "w", encoding="utf-8") as f:
        json.dump(metadata, f, indent=4)

    print("Dataset version stored successfully.")
