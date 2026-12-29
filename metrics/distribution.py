from collections import Counter


def compute_token_distribution(text: str, top_n: int = 10) -> dict:
    """
    Compute token frequency distribution.
    """

    tokens = text.split()
    counter = Counter(tokens)

    most_common = counter.most_common(top_n)

    return {
        "top_tokens": [
            {"token": token, "count": count}
            for token, count in most_common
        ],
        "unique_tokens": len(counter)
    }
