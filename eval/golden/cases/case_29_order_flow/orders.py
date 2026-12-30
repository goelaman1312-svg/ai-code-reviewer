from inventory import reserve_stock


def place_order(item_id, quantity):
    """Place an order for `quantity` units of `item_id`."""
    if not reserve_stock(quantity, item_id):
        return {"status": "rejected", "reason": "out of stock"}
    return {"status": "accepted", "item": item_id, "quantity": quantity}
