import time

class BudgetExceeded(RuntimeError):
    pass

class Budget:
    def __init__(self, tokens: int, seconds: int):
        self.remaining_tokens = tokens
        self.used_tokens = 0
        self.deadline = time.monotonic() + seconds

    def seconds(self, cap: int = 120) -> float:
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BudgetExceeded("Run time budget exhausted")
        return min(cap, remaining)

    def charge(self, tokens: int):
        if type(tokens) is not int or tokens < 0 or tokens > self.remaining_tokens:
            raise BudgetExceeded("Model token budget exhausted or usage invalid")
        self.remaining_tokens -= tokens
        self.used_tokens += tokens
