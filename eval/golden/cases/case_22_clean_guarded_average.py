def average_score(scores):
    """Return the average exam score of a student.

    A student who has not taken any exam yet has an empty list; their average is 0.0.
    """
    if not scores:
        return 0.0
    return sum(scores) / len(scores)
