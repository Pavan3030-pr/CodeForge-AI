import time

class BudgetExceeded(RuntimeError):
    pass

class RunCancelled(RuntimeError):
    pass

class Budget:
    def __init__(self, tokens: int, seconds: int, checkpoint=None):
        self.checkpoint = checkpoint or (lambda: None)
        self.remaining_tokens = tokens
        self.used_tokens = 0
        self.deadline = time.monotonic() + seconds

    def seconds(self, cap: int = 120) -> float:
        self.checkpoint()
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BudgetExceeded("Run time budget exhausted")
        return min(cap, remaining)

    def charge(self, tokens: int):
        if type(tokens) is not int or tokens < 0:
            raise BudgetExceeded("Model usage invalid")
        # Account for actual reported consumption even when the provider exceeds the cap.
        self.remaining_tokens -= tokens
        self.used_tokens += tokens
        if self.remaining_tokens < 0:
            raise BudgetExceeded("Provider exceeded remaining token budget")
        self.seconds()
