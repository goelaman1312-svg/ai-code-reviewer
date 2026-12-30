def find_by_title(books, text):
    """Return the books whose title contains `text`, ignoring upper and lower case."""
    needle = text.lower()
    return [b for b in books if needle in b.title.lower()]
