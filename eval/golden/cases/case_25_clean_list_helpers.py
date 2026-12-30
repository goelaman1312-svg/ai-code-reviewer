def add_tag(tag, tags=None):
    """Add a tag to a post. If no list is given, start a new empty one."""
    if tags is None:
        tags = []
    tags.append(tag)
    return tags


def remove_expired(sessions, now):
    """Return only the sessions whose expiry time has not passed yet."""
    return [s for s in sessions if s["expires_at"] >= now]
