import hmac


def authenticate(tokens_by_user, username, supplied_token):
    """Return True if the user exists and the supplied token matches the stored one."""
    stored = tokens_by_user.get(username)
    if stored is None:
        return False
    return hmac.compare_digest(stored.encode(), supplied_token.encode())


def is_support_user(role):
    """Support staff have the role 'support'."""
    return role == "support"
