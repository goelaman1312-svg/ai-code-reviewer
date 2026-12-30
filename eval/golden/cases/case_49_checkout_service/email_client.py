import smtplib

SMTP_HOST = "smtp.example.com"
SMTP_PASSWORD = "mailer-pass-2024!"


def send_receipt(to_address, body):
    """Email a receipt to the customer."""
    with smtplib.SMTP(SMTP_HOST, 587) as server:
        server.starttls()
        server.login("receipts@example.com", SMTP_PASSWORD)
        server.sendmail("receipts@example.com", to_address, body)
