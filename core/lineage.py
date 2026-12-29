import json
from pathlib import Path


class LineageTracker:

    def __init__(self, versions_dir: str = "data/versions"):
        self.versions_dir = Path(versions_dir)
        self.lineage_file = self.versions_dir / "lineage.json"

    def load_lineage(self) -> dict:
        if self.lineage_file.exists():
            with open(self.lineage_file, "r", encoding="utf-8") as f:
                return json.load(f)
        return {}

    def save_lineage(self, lineage_data: dict):
        with open(self.lineage_file, "w", encoding="utf-8") as f:
            json.dump(lineage_data, f, indent=4)

    def register_version(self, version_id: str, parent_version: str | None = None):
        lineage = self.load_lineage()

        lineage[version_id] = {
            "parent": parent_version
        }

        self.save_lineage(lineage)

    def get_ancestry(self, version_id: str) -> list:
        lineage = self.load_lineage()

        ancestry = []
        current = version_id

        while current:
            ancestry.append(current)
            parent = lineage.get(current, {}).get("parent")
            current = parent

        return ancestry
