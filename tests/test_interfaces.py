from comparison.report_generator import generate_comparison_report
from orchestration.system_controller import SystemController
from preprocessing.pipeline import run_preprocessing_pipeline


def test_text_pipeline_cleans_and_deduplicates():
    config = {"clean_text": True, "remove_duplicates": True}
    assert run_preprocessing_pipeline("Hi, there!\nhi there\nBye.", config) == "hi there\nbye"


def test_report_is_returned_as_text():
    report = generate_comparison_report({"drift_analysis": {"overall_drift_score": 1}})
    assert "overall_drift_score: 1" in report


def test_controller_creates_compares_and_runs_experiments(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "data" / "experiments").mkdir(parents=True)
    controller = SystemController()
    config = {"clean_text": True}
    first = controller.create_version("a b c", config)
    second = controller.create_version("a b c d", config)
    controller.compare_versions(first, second)
    assert "token_drift_percent" in capsys.readouterr().out
    assert len(controller.run_experiments("A.\nA.", config)) == 3


def test_main_versions_are_comparable_and_tracked(tmp_path, monkeypatch):
    from comparison.compare_versions import compare_versions
    from core.lineage import LineageTracker
    from core.version_manager import create_dataset_version

    monkeypatch.chdir(tmp_path)
    (tmp_path / "data" / "raw").mkdir(parents=True)
    (tmp_path / "data" / "raw" / "sms_spam.csv").write_text("label,text\nham,Hello 1\nspam,\n")
    first = create_dataset_version({"lowercase": False})
    second = create_dataset_version({"lowercase": True})
    assert compare_versions(first, second)["config_diff"]
    assert set(LineageTracker().load_lineage()) == {first, second}
