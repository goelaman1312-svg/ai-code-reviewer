def remove_expired(sessions, now):
    """Remove every session whose expiry time has passed and return the list."""
    for session in sessions:
        if session["expires_at"] < now:
            sessions.remove(session)
    return sessions
