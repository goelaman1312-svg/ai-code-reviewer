def retry_delay(attempt):
    """Return how long to wait before retry number `attempt`, in MILLISECONDS."""
    return 500 * (2 ** attempt)
