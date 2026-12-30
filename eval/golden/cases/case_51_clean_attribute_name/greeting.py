from models import User


def greet(user: User) -> str:
    """Return a greeting that uses the user's name."""
    return f"Hello, {user.full_name}!"
