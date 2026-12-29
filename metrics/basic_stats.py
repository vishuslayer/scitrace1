def compute_basic_metrics(text: str) -> dict:
    """
    Compute basic statistical metrics for the dataset.
    """

    tokens = text.split()
    lines = text.splitlines()

    return {
        "num_characters": len(text),
        "num_tokens": len(tokens),
        "num_lines": len(lines),
        "vocabulary_size": len(set(tokens)),
        "average_token_length": (
            sum(len(token) for token in tokens) / len(tokens)
            if tokens else 0
        )
    }
