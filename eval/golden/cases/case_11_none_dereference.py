def get_city(profile):
    """Return the user's city in Title Case.

    `profile` is a dict. The "address" key is optional and many users don't have one.
    """
    return profile.get("address").get("city").strip().title()
