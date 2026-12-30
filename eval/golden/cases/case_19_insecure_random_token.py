import random
import string


def generate_reset_token():
    """Create the secret token emailed to a user for a password reset."""
    alphabet = string.ascii_letters + string.digits
    return "".join(random.choice(alphabet) for _ in range(32))
