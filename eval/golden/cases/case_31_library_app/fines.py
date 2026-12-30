def late_fee(days_late, daily_rate=0.25, max_fee=10.0):
    """Fee for a late book: 25 cents per day, never more than $10. No fee if not late."""
    if days_late <= 0:
        return 0.0
    return min(days_late * daily_rate, max_fee)
