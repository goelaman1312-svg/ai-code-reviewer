def is_admin(user):
    """`user` is a dict loaded from JSON, e.g. {"name": "sam", "role": "admin"}."""
    return user["role"] is "admin"
