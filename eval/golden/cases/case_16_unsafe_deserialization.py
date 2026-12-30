import base64
import pickle


def load_user_prefs(cookie_value):
    """Restore the user's saved preferences from the `prefs` cookie.

    The cookie value is sent by the user's browser with every request.
    """
    raw = base64.b64decode(cookie_value)
    return pickle.loads(raw)
