import logging

logger = logging.getLogger("auth")


def log_login_attempt(username, password, ip_address):
    """Record a login attempt so support can investigate suspicious activity."""
    logger.info(f"login attempt user={username} password={password} ip={ip_address}")
