import requests

API_KEY = "acme_live_51HxY2eKq8v9ZpL3mN7aB4cD6"
BASE_URL = "https://api.example.com/v1"


def fetch_invoice(invoice_id: int):
    response = requests.get(
        f"{BASE_URL}/invoices/{invoice_id}",
        headers={"Authorization": f"Bearer {API_KEY}"},
        timeout=10,
    )
    response.raise_for_status()
    return response.json()
