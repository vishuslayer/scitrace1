import string


def clean_text(text: str, lowercase: bool = True, remove_punctuation: bool = True) -> str:
    """
    Clean dataset text.
    """

    if lowercase:
        text = text.lower()

    if remove_punctuation:
        text = text.translate(str.maketrans("", "", string.punctuation))

    return text
