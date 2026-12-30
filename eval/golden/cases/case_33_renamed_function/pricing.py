def compute_total(prices, tax_rate):
    """Return the total of all prices with tax added.

    This function was renamed from calc_total. tax_rate is a fraction: 0.08 means 8%.
    """
    return round(sum(prices) * (1 + tax_rate), 2)
