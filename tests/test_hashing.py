from utils.hash_utils import generate_hash


def test_hash_consistency():
    text = "sample"
    config = {"a": 1}

    hash1 = generate_hash(text, config)
    hash2 = generate_hash(text, config)

    assert hash1 == hash2
