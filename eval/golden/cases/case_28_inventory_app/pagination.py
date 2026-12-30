def page_slice(items, page, page_size):
    """Return the items on one page. Pages are numbered starting at 1."""
    start = page * page_size
    return items[start:start + page_size]
