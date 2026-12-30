def fetch_with_retry(fetch, max_attempts=3):
    """Call fetch() until it succeeds. Give up after max_attempts failed tries."""
    attempts = 0
    while attempts < max_attempts:
        try:
            return fetch()
        except ConnectionError:
            pass
    raise ConnectionError("gave up after repeated failures")
