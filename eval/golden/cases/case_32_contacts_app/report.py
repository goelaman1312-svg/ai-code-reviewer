from stats import name_stats


def build_summary(names):
    """One-line summary shown above the contact list."""
    count, longest = name_stats(names)
    return f"{count} contacts; longest name: {longest or 'n/a'}"
