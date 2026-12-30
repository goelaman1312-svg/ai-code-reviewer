import os

UPLOAD_DIR = os.path.realpath("/var/app/uploads")


def read_upload(filename):
    """Return the bytes of a file the user uploaded earlier.

    `filename` comes straight from the URL query string.
    """
    path = os.path.realpath(os.path.join(UPLOAD_DIR, filename))
    if os.path.commonpath([UPLOAD_DIR, path]) != UPLOAD_DIR:
        raise PermissionError("path is outside the upload directory")
    with open(path, "rb") as f:
        return f.read()
