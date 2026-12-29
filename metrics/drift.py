def compute_drift(metrics_a: dict, metrics_b: dict) -> dict:
    """
    Compute drift between two metric profiles.
    """

    basic_a = metrics_a.get("basic_stats", {})
    basic_b = metrics_b.get("basic_stats", {})

    entropy_a = metrics_a.get("entropy", 0)
    entropy_b = metrics_b.get("entropy", 0)

    # Token drift
    tokens_a = basic_a.get("num_tokens", 0)
    tokens_b = basic_b.get("num_tokens", 0)

    token_change = tokens_b - tokens_a
    token_percent = ((token_change / tokens_a) * 100) if tokens_a != 0 else 0

    # Vocabulary drift
    vocab_a = basic_a.get("vocabulary_size", 0)
    vocab_b = basic_b.get("vocabulary_size", 0)

    vocab_change = vocab_b - vocab_a
    vocab_percent = ((vocab_change / vocab_a) * 100) if vocab_a != 0 else 0

    # Entropy drift
    entropy_change = entropy_b - entropy_a
    entropy_percent = ((entropy_change / entropy_a) * 100) if entropy_a != 0 else 0

    # Combined score
    drift_score = (
        abs(token_percent)
        + abs(vocab_percent)
        + abs(entropy_percent)
    )

    return {
        "token_drift_percent": round(token_percent, 2),
        "vocabulary_drift_percent": round(vocab_percent, 2),
        "entropy_drift_percent": round(entropy_percent, 2),
        "overall_drift_score": round(drift_score, 2)
    }
