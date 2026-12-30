def clone_settings(settings):
    """Return an independent copy of a settings dict.

    Changing the copy must never change the original. The dict contains nested dicts,
    for example {"theme": {"color": "blue"}, "limits": {"max_items": 50}}.
    """
    return settings.copy()
