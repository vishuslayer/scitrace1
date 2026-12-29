import pandas as pd

from preprocessing.cleaner import clean_text
from preprocessing.deduplicator import remove_duplicate_lines

def preprocess_text(text, config):
    if config.get("remove_punctuation", False):
        text = clean_text(text, lowercase=False, remove_punctuation=True)

    if config.get("lowercase", False):
        text = text.lower()

    if config.get("remove_numbers", False):
        text = ''.join([c for c in text if not c.isdigit()])

    tokens = text.split()

    if config.get("remove_short_words", False):
        min_len = config.get("min_word_length", 3)
        tokens = [t for t in tokens if len(t) >= min_len]

    return " ".join(tokens)


def apply_preprocessing(df, config):
    df = df.copy()
    df["text"] = df["text"].fillna("").astype(str).apply(lambda x: preprocess_text(x, config))

    if config.get("deduplicate", False) or config.get("remove_duplicates", False):
        df = df.drop_duplicates(subset=["text"])

    return df


def run_preprocessing_pipeline(text: str, config: dict) -> str:
    """Line-preserving preprocessing for plain-text datasets."""
    if config.get("clean_text", False):
        text = "\n".join(
            clean_text(
                line,
                lowercase=config.get("lowercase", True),
                remove_punctuation=config.get("remove_punctuation", True),
            )
            for line in text.splitlines()
        )
    if config.get("remove_duplicates", False):
        text = remove_duplicate_lines(text)
    return text
