def item_to_csv_row(item):
    """Turn an item into one CSV line. Item names can contain commas and quotes."""
    return ",".join([item.sku, item.name, str(item.quantity), str(item.price)])
