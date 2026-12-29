import hashlib
import json


def generate_hash(dataset_text: str, config: dict) -> str:
    """Deterministic hash of dataset text and config."""
    combined = dataset_text + json.dumps(config, sort_keys=True)
    return hashlib.sha256(combined.encode()).hexdigest()
