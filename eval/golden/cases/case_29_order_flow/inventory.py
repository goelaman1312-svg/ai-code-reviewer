STOCK = {"A100": 5, "B200": 0}


def reserve_stock(item_id, quantity):
    """Reserve `quantity` units of `item_id`.

    Return True on success, or False if there is not enough stock.
    """
    if STOCK.get(item_id, 0) < quantity:
        return False
    STOCK[item_id] -= quantity
    return True
