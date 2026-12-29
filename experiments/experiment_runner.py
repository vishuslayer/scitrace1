from core.version_manager import VersionManager
from preprocessing.pipeline import run_preprocessing_pipeline
from experiments.experiment_configs import get_experiment_variants


def run_experiments(dataset_text: str, base_config: dict):
    """
    Run preprocessing experiments and create multiple versions.
    """

    vm = VersionManager()

    variants = get_experiment_variants(base_config)

    created_versions = []

    for config in variants:
        processed_text = run_preprocessing_pipeline(dataset_text, config)
        version_id = vm.create_version(processed_text, config)
        created_versions.append(version_id)

        print(f"Experiment version created: {version_id}")

    return created_versions
