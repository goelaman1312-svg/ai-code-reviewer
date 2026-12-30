def total_value(items):
    """Total money tied up in stock: quantity times price, summed over all items."""
    return sum(i.quantity * i.price for i in items)
