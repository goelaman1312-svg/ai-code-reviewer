def is_admin_login(username, password):
    """Check the login form of the admin panel."""
    return username == "admin" and password == "admin123"
