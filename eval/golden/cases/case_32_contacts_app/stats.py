def name_stats(names):
    """Return a tuple (count, longest_name). longest_name is '' for an empty list."""
    longest = max(names, key=len, default="")
    return len(names), longest
