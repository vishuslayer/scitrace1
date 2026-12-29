from sklearn.feature_extraction.text import CountVectorizer


def create_vectorizer():
    """
    Create and return a CountVectorizer.
    """
    return CountVectorizer()


def fit_transform(vectorizer, texts: list[str]):
    return vectorizer.fit_transform(texts)


def transform(vectorizer, texts: list[str]):
    return vectorizer.transform(texts)
