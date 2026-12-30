import requests


def download_invoice(invoice_url: str) -> bytes:
    """Download a customer's invoice PDF from the billing service."""
    response = requests.get(invoice_url, verify=False, timeout=10)
    response.raise_for_status()
    return response.content
