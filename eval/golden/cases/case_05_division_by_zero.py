def average_score(scores):
    """Return the average exam score of a student.

    A student who has not taken any exam yet has an empty list.
    """
    return sum(scores) / len(scores)
