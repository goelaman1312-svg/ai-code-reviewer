from mailer import send_email


def notify_shipped(user_email, order_id):
    """Tell a customer that their order has shipped."""
    send_email(
        user_email,
        f"Order {order_id} shipped",
        f"Your order {order_id} has shipped.",
    )
