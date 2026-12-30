import hmac
import ipaddress
import secrets
import subprocess


def generate_reset_token():
    """Create the secret token emailed to a user for a password reset."""
    return secrets.token_urlsafe(32)


def tokens_match(supplied: str, expected: str) -> bool:
    return hmac.compare_digest(supplied.encode(), expected.encode())


def ping_host(host):
    """Check whether an IP address is reachable. `host` is entered by the user."""
    address = ipaddress.ip_address(host)  # raises ValueError for anything else
    result = subprocess.run(
        ["ping", "-c", "1", str(address)], capture_output=True, text=True, timeout=5
    )
    return result.returncode == 0
