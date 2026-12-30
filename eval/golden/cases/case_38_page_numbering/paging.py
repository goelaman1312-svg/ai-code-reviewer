def get_page(items, page, page_size=10):
    """Return one page of items. `page` starts at 0: page 0 is the first page."""
    start = page * page_size
    return items[start:start + page_size]
