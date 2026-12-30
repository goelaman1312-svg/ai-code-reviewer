from models import User


def can_open_support_desk(user: User) -> bool:
    """Only users with the role 'support' may open the support desk."""
    return user.role == "support"
