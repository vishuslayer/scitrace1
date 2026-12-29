import json
from pathlib import Path
from datetime import datetime


EXPERIMENTS_PATH = Path("data") / "experiments"
EXPERIMENTS_PATH.mkdir(parents=True, exist_ok=True)


def log_experiment(experiment_name: str, config: dict, created_versions: list[str]):
    """
    Log experiment details to JSON file.
    """

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{experiment_name}_{timestamp}.json"
    path = EXPERIMENTS_PATH / filename

    experiment_record = {
        "experiment_name": experiment_name,
        "timestamp": timestamp,
        "config_used": config,
        "created_versions": created_versions
    }

    with open(path, "w", encoding="utf-8") as f:
        json.dump(experiment_record, f, indent=4)

    print(f"Experiment logged: {path}")
