import math
from collections import Counter


def compute_entropy(text: str) -> float:
    """
    Compute Shannon entropy of token distribution.
    """

    tokens = text.split()

    if not tokens:
        return 0.0

    counter = Counter(tokens)
    total = len(tokens)

    entropy = 0.0

    for count in counter.values():
        probability = count / total
        entropy -= probability * math.log2(probability)

    return round(entropy, 4)
