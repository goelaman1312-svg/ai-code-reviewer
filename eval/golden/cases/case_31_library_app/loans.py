from books import Book


def borrow(book: Book) -> bool:
    """Lend one copy if any are left. Return True if the loan succeeded."""
    if book.copies <= 0:
        return False
    book.copies -= 1
    return True


def give_back(book: Book) -> None:
    """Put one copy back on the shelf."""
    book.copies += 1
