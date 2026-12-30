import subprocess


def ping_host(host):
    """Check whether a host is reachable. `host` is entered by the user in a web form."""
    result = subprocess.run(
        f"ping -c 1 {host}", shell=True, capture_output=True, text=True, timeout=5
    )
    return result.returncode == 0
