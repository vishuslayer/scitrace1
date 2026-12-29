from metrics.basic_stats import compute_basic_metrics


def test_basic_metrics():
    text = "hello world hello"
    metrics = compute_basic_metrics(text)

    assert metrics["num_tokens"] == 3
    assert metrics["vocabulary_size"] == 2
