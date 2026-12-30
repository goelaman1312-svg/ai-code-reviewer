def cart_total(cart):
    """Sum the price of every item in the cart. Each item is a dict with a 'price' number."""
    return sum(item["price"] for item in cart)
