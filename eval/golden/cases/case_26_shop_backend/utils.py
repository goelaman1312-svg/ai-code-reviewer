def format_currency(amount):
    """Format a number as US dollars, e.g. 1234.5 becomes '$1,234.50'."""
    return f"${amount:,.2f}"
