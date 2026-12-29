from core.version_manager import VersionManager
from preprocessing.pipeline import run_preprocessing_pipeline
from comparison.compare_versions import compare_versions
from comparison.report_generator import generate_report
from experiments.experiment_runner import run_experiments
from experiments.experiment_logger import log_experiment
from visualization.lineage_visual import visualize_lineage


class SystemController:

    def __init__(self):
        self.vm = VersionManager()

    # -------------------------------
    # CREATE VERSION
    # -------------------------------
    def create_version(self, dataset_text: str, config: dict) -> str:
        processed = run_preprocessing_pipeline(dataset_text, config)
        version_id = self.vm.create_version(processed, config)
        return version_id

    # -------------------------------
    # COMPARE VERSIONS
    # -------------------------------
    def compare_versions(self, v1: str, v2: str):
        result = compare_versions(v1, v2)
        generate_report(result)

    # -------------------------------
    # RUN EXPERIMENTS
    # -------------------------------
    def run_experiments(self, dataset_text: str, base_config: dict):
        versions = run_experiments(dataset_text, base_config)
        log_experiment("automated_experiment", base_config, versions)
        return versions

    # -------------------------------
    # VISUALIZE LINEAGE
    # -------------------------------
    def show_lineage(self):
        visualize_lineage()
