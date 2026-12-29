import json
from pathlib import Path
import matplotlib.pyplot as plt


LINEAGE_PATH = Path("data") / "versions" / "lineage.json"


def load_lineage() -> dict:
    """
    Load lineage.json file.
    """
    if not LINEAGE_PATH.exists():
        print("No lineage file found.")
        return {}

    with open(LINEAGE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def visualize_lineage() -> None:
    """
    Visualize dataset version lineage.
    """

    lineage = load_lineage()

    if not lineage:
        print("No lineage data available.")
        return

    versions = list(lineage.keys())

    plt.figure()

    for i, version in enumerate(versions):
        plt.text(0.5, i, version[:8], ha="center")

    plt.yticks(range(len(versions)), versions)
    plt.xticks([])
    plt.title("Dataset Version Lineage")

    plt.show()
