import asyncio
import time

TOKENS_PER_MINUTE = 7000
REQUESTS_PER_MINUTE = 25


class Budget:
    def __init__(self, max_tokens: int):
        self.max_tokens = max_tokens
        self.used = 0
        self.calls = 0
        self.estimate = 1500
        self.window: list[tuple[float, int]] = []

    def exhausted(self) -> bool:
        return self.used + self.estimate > self.max_tokens

    async def wait(self) -> None:
        while True:
            now = time.monotonic()
            self.window = [(t, n) for t, n in self.window if now - t < 60]
            tokens = sum(n for _, n in self.window)
            if not self.window or (
                tokens + self.estimate <= TOKENS_PER_MINUTE and len(self.window) < REQUESTS_PER_MINUTE
            ):
                return
            await asyncio.sleep(max(0.5, 60 - (now - self.window[0][0]) + 0.1))

    def record(self, tokens: int) -> None:
        self.window.append((time.monotonic(), tokens))
        self.used += tokens
        self.calls += 1
        self.estimate = max(500, self.used // self.calls)