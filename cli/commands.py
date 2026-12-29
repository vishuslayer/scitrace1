import json
from core.version_manager import VersionManager
from comparison.compare_versions import compare_versions
from comparison.report_generator import generate_comparison_report
from pathlib import Path


CONFIG_PATH = "config.json"
VERSIONS_DIR = Path("data/versions")


def load_config() -> dict:
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def load_dataset(dataset_path: str) -> str:
    with open(dataset_path, "r", encoding="utf-8") as f:
        return f.read()


# ------------------------------
# CREATE VERSION COMMAND
# ------------------------------
def create_version_command():
    config = load_config()

    if "dataset_path" not in config:
        raise ValueError("Missing 'dataset_path' in config.json")

    dataset_text = load_dataset(config["dataset_path"])

    vm = VersionManager()
    version_id = vm.create_version(dataset_text, config)

    print("\nGenerated Dataset Version ID:")
    print(version_id)


# ------------------------------
# COMPARE COMMAND
# ------------------------------
def compare_command(version_a: str, version_b: str):
    result = compare_versions(version_a, version_b)
    report = generate_comparison_report(result)

    print("\n")
    print(report)


# ------------------------------
# SHOW LINEAGE COMMAND
# ------------------------------
def lineage_command():
    lineage_path = VERSIONS_DIR / "lineage.json"

    if not lineage_path.exists():
        print("No lineage found.")
        return

    with open(lineage_path, "r", encoding="utf-8") as f:
        lineage = json.load(f)

    print("\n=== Version Lineage ===")
    for version, data in lineage.items():
        parent = data.get("parent")
        print(f"Version: {version} | Parent: {parent}")
