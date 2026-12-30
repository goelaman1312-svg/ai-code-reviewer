import time


class Account:
    """A bank account. withdraw() is called concurrently from many worker threads."""

    def __init__(self, balance):
        self.balance = balance

    def withdraw(self, amount):
        if self.balance >= amount:
            time.sleep(0.001)  # simulate writing to the ledger
            self.balance -= amount
            return True
        return False
