from users import find_user


def get_display_name(users, user_id):
    """Return the name shown on the profile page for the id taken from the URL."""
    user = find_user(users, user_id)
    if user is None:
        return "Unknown user"
    return user["name"].title()
