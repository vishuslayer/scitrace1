from sklearn.linear_model import LogisticRegression


def create_classifier():
    """
    Create logistic regression classifier.
    """
    return LogisticRegression(max_iter=1000)
