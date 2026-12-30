from paging import get_page


def list_products(products, query_params):
    """Show one page of products.

    The page number in the URL starts at 1: ?page=1 is the first page.
    """
    page_number = max(int(query_params.get("page", 1)), 1)
    return get_page(products, page_number - 1)
