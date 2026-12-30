import os

UPLOAD_DIR = "/var/app/uploads"


def read_upload(filename):
    """Return the bytes of a file the user uploaded earlier.

    `filename` comes straight from the URL query string.
    """
    path = os.path.join(UPLOAD_DIR, filename)
    with open(path, "rb") as f:
        return f.read()
