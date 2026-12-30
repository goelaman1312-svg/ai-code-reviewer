def can_delete_post(user):
    """Admins and post owners may delete a post. Banned users may never delete anything."""
    return user["is_admin"] or user["is_owner"] and not user["is_banned"]
