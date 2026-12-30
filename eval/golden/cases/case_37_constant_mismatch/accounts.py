def can_log_in(account):
    """Only accounts with the status 'active' may log in."""
    return account["status"] == "ACTIVE"
