from metrics.basic_stats import compute_basic_metrics
from metrics.distribution import compute_token_distribution
from metrics.entropy import compute_entropy


def build_full_metrics(text: str) -> dict:
    """
    Build complete metrics profile for a dataset version.
    """

    basic = compute_basic_metrics(text)
    distribution = compute_token_distribution(text)
    entropy = compute_entropy(text)

    return {
        "basic_stats": basic,
        "distribution": distribution,
        "entropy": entropy
    }
