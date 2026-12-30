from stats import summarize


def build_report(values):
    """Build the one-line text shown on the dashboard."""
    mean = summarize(values)
    return f"Average value: {mean:.2f}"
