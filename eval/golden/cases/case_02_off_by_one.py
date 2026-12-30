def total_price(prices):
    """Return the sum of all item prices in the cart."""
    total = 0
    for i in range(len(prices) - 1):
        total += prices[i]
    return total
