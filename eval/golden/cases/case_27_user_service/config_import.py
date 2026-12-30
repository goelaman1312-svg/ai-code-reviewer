import yaml


def import_settings(uploaded_text):
    """Load the settings file a user uploads on the admin page."""
    return yaml.load(uploaded_text, Loader=yaml.Loader)
