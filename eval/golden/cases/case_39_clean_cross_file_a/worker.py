import time

from timer import retry_delay


def wait_before_retry(attempt):
    """Pause the worker before the next retry."""
    time.sleep(retry_delay(attempt) / 1000)  # milliseconds to seconds
