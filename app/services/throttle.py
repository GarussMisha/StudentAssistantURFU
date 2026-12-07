"""In-process троттлинг входа: 5 неудач за 15 минут по `email+IP`.

Контракт — docs/research/07 FR-6 (SEC-03): блокировка на 15 минут и `Retry-After`.
Счётчики живут в памяти процесса; рестарт их сбрасывает — принято для 1–2
пользователей.
"""

import math
import time
from collections import defaultdict, deque

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
BLOCK_SECONDS = 15 * 60
MAX_KEYS = 10_000


class LoginThrottle:
    """Счётчик неудачных попыток по паре `(email, ip)`."""

    def __init__(
        self,
        *,
        max_failures: int = MAX_FAILURES,
        window_seconds: float = WINDOW_SECONDS,
        block_seconds: float = BLOCK_SECONDS,
        max_keys: int = MAX_KEYS,
    ) -> None:
        self.max_failures = max_failures
        self.window_seconds = window_seconds
        self.block_seconds = block_seconds
        self.max_keys = max_keys
        self._failures: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._next_sweep = 0.0

    def _prune(self, key: tuple[str, str], now: float) -> deque[float]:
        failures = self._failures[key]
        threshold = now - self.window_seconds
        while failures and failures[0] < threshold:
            failures.popleft()
        if not failures:
            self._failures.pop(key, None)
            return deque()
        return failures

    def _sweep(self, now: float) -> None:
        """Удалить просроченные ключи не чаще раза в окно."""
        if now < self._next_sweep:
            return
        self._next_sweep = now + self.window_seconds
        for key in list(self._failures):
            self._prune(key, now)

    def _enforce_cap(self) -> None:
        """Держать число ключей в пределах `max_keys`, вытесняя самые старые."""
        overflow = len(self._failures) - self.max_keys
        if overflow <= 0:
            return
        oldest = sorted(self._failures, key=lambda key: self._failures[key][-1])[:overflow]
        for key in oldest:
            self._failures.pop(key, None)

    def retry_after(self, email: str, ip: str, *, now: float | None = None) -> int | None:
        """Секунды до конца блокировки или `None`, если вход разрешён."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        failures = self._prune((email, ip), current)
        if len(failures) < self.max_failures:
            return None
        remaining = failures[-1] + self.block_seconds - current
        return max(1, math.ceil(remaining))

    def register_failure(self, email: str, ip: str, *, now: float | None = None) -> None:
        """Учесть неудачную попытку."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        failures = self._prune((email, ip), current)
        failures.append(current)
        while len(failures) > self.max_failures:
            failures.popleft()
        self._failures[(email, ip)] = failures
        self._enforce_cap()

    def reset(self, email: str, ip: str) -> None:
        """Успешный вход очищает счётчик пары."""
        self._failures.pop((email, ip), None)

    def clear(self) -> None:
        """Сбросить все счётчики (тесты, перезапуск)."""
        self._failures.clear()


_throttle = LoginThrottle()


def get_login_throttle() -> LoginThrottle:
    """Общий счётчик процесса."""
    return _throttle
