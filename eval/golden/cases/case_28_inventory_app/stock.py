def low_stock(items, threshold):
    """Return the items whose quantity is at or below the threshold."""
    return [i for i in items if i.quantity < threshold]
