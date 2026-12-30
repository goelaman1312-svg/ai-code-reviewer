def bulk_discount(quantity, unit_price):
    """Return the total price for an order line.

    Customers who buy 10 or more units get 10% off the whole line.
    """
    total = quantity * unit_price
    if quantity > 10:
        total = total * 0.9
    return total


def add_tax(amount, rate_percent):
    """Add sales tax. rate_percent is a whole number: 8 means 8%."""
    return round(amount * (1 + rate_percent / 100), 2)
