def remove_item(cart, item_id):
    """Remove the item with this id from the cart.

    `cart` is a list of dicts like {"id": 17, "name": "mug", "price": 8.5}.
    Item ids are not positions in the list.
    """
    cart.pop(item_id)
    return cart
