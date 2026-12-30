def find_user(users, user_id):
    """Return the user dict with this id, or None if there is no such user."""
    for user in users:
        if user["id"] == user_id:
            return user
    return None
