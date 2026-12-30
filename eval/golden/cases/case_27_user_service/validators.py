def is_valid_age(age):
    """Ages must be whole numbers from 0 to 120, both included."""
    return isinstance(age, int) and not isinstance(age, bool) and 0 <= age <= 120
