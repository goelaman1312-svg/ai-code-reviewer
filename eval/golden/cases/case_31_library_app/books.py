from dataclasses import dataclass


@dataclass
class Book:
    isbn: str
    title: str
    copies: int
