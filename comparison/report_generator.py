def generate_comparison_report(comparison_result: dict) -> str:
    report_lines = []

    report_lines.append("---- Drift Analysis ----")
    drift = comparison_result.get("drift_analysis", {})
    for key, value in drift.items():
        report_lines.append(f"{key}: {value}")

    report_lines.append("\n---- Drift Alert ----")
    alert = comparison_result.get("drift_alert", {})
    for key, value in alert.items():
        report_lines.append(f"{key}: {value}")

    report_lines.append("\n---- Model Impact ----")
    impact = comparison_result.get("model_impact", {})
    for key, value in impact.items():
        report_lines.append(f"{key}: {value}")

    return "\n".join(report_lines)


def generate_report(comparison_result: dict) -> None:
    print(generate_comparison_report(comparison_result))
