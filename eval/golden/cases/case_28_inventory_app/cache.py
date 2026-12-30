def is_fresh(cached_at, now, ttl_seconds):
    """A cached value is fresh while it is younger than ttl_seconds."""
    return now - cached_at < ttl_seconds
