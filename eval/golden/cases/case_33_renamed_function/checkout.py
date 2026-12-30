from pricing import calc_total


def checkout(prices):
    """Return the amount to charge the customer."""
    return calc_total(prices, 0.08)
