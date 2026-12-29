def classify_drift(drift_score: float) -> str:
    """
    Classify drift severity based on overall drift score.
    """

    if drift_score < 10:
        return "LOW"
    elif drift_score < 30:
        return "MODERATE"
    elif drift_score < 60:
        return "HIGH"
    else:
        return "CRITICAL"


def generate_drift_alert(drift_analysis: dict) -> dict:
    """
    Generate intelligent drift alert.
    """

    score = drift_analysis.get("overall_drift_score", 0)
    severity = classify_drift(score)

    alert_message = ""

    if severity == "LOW":
        alert_message = "Minor dataset variation detected."
    elif severity == "MODERATE":
        alert_message = "Noticeable dataset changes detected."
    elif severity == "HIGH":
        alert_message = "Significant dataset shift detected. Model performance may be impacted."
    else:
        alert_message = "CRITICAL dataset drift detected. Immediate review recommended."

    return {
        "drift_score": score,
        "severity": severity,
        "message": alert_message
    }
