import statistics


def summarize(values):
    """Return a tuple (mean, median) for a non-empty list of numbers."""
    return statistics.mean(values), statistics.median(values)
