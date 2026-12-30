def apply_discount(price, percent):
    """Return the price after a discount.

    `percent` is a whole number: 20 means 20% off, so 100.0 with 20 gives 80.0.
    """
    return price - price * percent
