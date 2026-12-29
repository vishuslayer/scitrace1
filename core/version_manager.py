import os
import json
import pandas as pd
from preprocessing.pipeline import apply_preprocessing
from core.hashing import generate_version_hash
from core.lineage import LineageTracker
from core.storage import store_version
from metrics.metrics_builder import build_full_metrics


RAW_DATA_PATH = "data/raw/sms_spam.csv"
VERSIONS_PATH = "data/versions"


def create_dataset_version(config):
    # Load raw data
    df = pd.read_csv(RAW_DATA_PATH)

    # Read raw file as bytes for hashing
    with open(RAW_DATA_PATH, "rb") as f:
        raw_bytes = f.read()

    # Generate hash
    version_id = generate_version_hash(raw_bytes, config)
    version_folder = os.path.join(VERSIONS_PATH, version_id)

    if os.path.exists(version_folder):
        print(f"Version already exists: {version_id}")
        return version_id

    # Apply preprocessing
    processed_df = apply_preprocessing(df, config)

    # Create folder
    os.makedirs(version_folder)

    # Save processed data
    processed_df.to_csv(os.path.join(version_folder, "processed.csv"), index=False)

    # Save config
    with open(os.path.join(version_folder, "config_snapshot.json"), "w") as f:
        json.dump(config, f, indent=4)

    # Save metadata
    metadata = {
        "version_id": version_id,
        "num_samples": len(processed_df)
    }

    with open(os.path.join(version_folder, "metadata.json"), "w") as f:
        json.dump(metadata, f, indent=4)

    with open(os.path.join(version_folder, "metrics.json"), "w") as f:
        json.dump(build_full_metrics("\n".join(processed_df["text"])), f, indent=4)

    LineageTracker(VERSIONS_PATH).register_version(version_id)

    print(f"Created new version: {version_id}")
    return version_id


class VersionManager:
    """Text-based version interface used by the CLI, experiments and tests.

    Interim adapter over the existing hashing and storage functions.
    """

    def create_version(self, dataset_text: str, config: dict) -> str:
        version_id = generate_version_hash(dataset_text.encode("utf-8"), config)
        if not os.path.exists(os.path.join(VERSIONS_PATH, version_id)):
            store_version(version_id, dataset_text, config)
            LineageTracker(VERSIONS_PATH).register_version(version_id)
        return version_id
