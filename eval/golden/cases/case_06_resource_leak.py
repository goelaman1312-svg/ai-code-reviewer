def read_config(path):
    """Read a config file and return its text. Empty files are not allowed."""
    f = open(path)
    data = f.read()
    if not data.strip():
        raise ValueError("config file is empty")
    f.close()
    return data
