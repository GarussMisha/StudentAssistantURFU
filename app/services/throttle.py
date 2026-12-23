"""In-process троттлинг: вход (5 неудач / 15 минут по `email+IP`) и
регистрация (10 попыток / 15 минут по IP).

Контракт — docs/research/07 FR-6 (SEC-03) и дельта `user-accounts`: вход
блокируется на 15 минут с `Retry-After`, регистрация ограничена скользящим окном.
Счётчики живут в памяти процесса; рестарт их сбрасывает — принято для 1–2
пользователей.
"""

import math
import time
from collections import defaultdict, deque
from collections.abc import Hashable

MAX_FAILURES = 5
WINDOW_SECONDS = 15 * 60
BLOCK_SECONDS = 15 * 60
MAX_KEYS = 10_000

EMAIL_MAX_FAILURES = 20
EMAIL_BLOCK_SECONDS = 15 * 60

REGISTRATION_MAX_ATTEMPTS = 10
REGISTRATION_WINDOW_SECONDS = 15 * 60

PASSWORD_CHANGE_MAX_FAILURES = 5
PASSWORD_CHANGE_WINDOW_SECONDS = 15 * 60


class _SlidingWindow:
    """Метки времени по ключу: скользящее окно и мягкий предел числа ключей."""

    def __init__(self, *, window_seconds: float, max_keys: int) -> None:
        self.window_seconds = window_seconds
        self.max_keys = max_keys
        self._events: dict[Hashable, deque[float]] = defaultdict(deque)
        self._next_sweep = 0.0

    def _prune(self, key: Hashable, now: float) -> deque[float]:
        events = self._events[key]
        threshold = now - self.window_seconds
        while events and events[0] < threshold:
            events.popleft()
        if not events:
            self._events.pop(key, None)
            return deque()
        return events

    def _sweep(self, now: float) -> None:
        """Удалить просроченные ключи не чаще раза в окно."""
        if now < self._next_sweep:
            return
        self._next_sweep = now + self.window_seconds
        for key in list(self._events):
            self._prune(key, now)

    def _enforce_cap(self) -> None:
        """Держать число ключей в пределах `max_keys`, вытесняя самые старые."""
        self._cap(self._events)

    def _cap(self, store: dict[Hashable, deque[float]]) -> None:
        overflow = len(store) - self.max_keys
        if overflow <= 0:
            return
        oldest = sorted(store, key=lambda key: store[key][-1])[:overflow]
        for key in oldest:
            store.pop(key, None)

    def clear(self) -> None:
        """Сбросить все счётчики (тесты, перезапуск)."""
        self._events.clear()
        self._next_sweep = 0.0


class LoginThrottle(_SlidingWindow):
    """Счётчики неудач по паре `(email, ip)` и по email; явные блокировки."""

    def __init__(
        self,
        *,
        max_failures: int = MAX_FAILURES,
        window_seconds: float = WINDOW_SECONDS,
        block_seconds: float = BLOCK_SECONDS,
        max_email_failures: int = EMAIL_MAX_FAILURES,
        email_block_seconds: float = EMAIL_BLOCK_SECONDS,
        max_keys: int = MAX_KEYS,
    ) -> None:
        super().__init__(window_seconds=window_seconds, max_keys=max_keys)
        self.max_failures = max_failures
        self.block_seconds = block_seconds
        self.max_email_failures = max_email_failures
        self.email_block_seconds = email_block_seconds
        self._blocked: dict[tuple[str, str], float] = {}
        self._email_events: dict[str, deque[float]] = defaultdict(deque)
        self._email_blocked: dict[str, float] = {}

    def _block_until(self, key: tuple[str, str], now: float) -> float | None:
        """Время конца блокировки или `None`; истёкшую блокировку снимает."""
        until = self._blocked.get(key)
        if until is None:
            return None
        if now < until:
            return until
        self._blocked.pop(key, None)
        self._events.pop(key, None)
        return None

    def _email_block_until(self, email: str, now: float) -> float | None:
        """Блокировка по email независимо от IP; истёкшую снимает."""
        until = self._email_blocked.get(email)
        if until is None:
            return None
        if now < until:
            return until
        self._email_blocked.pop(email, None)
        self._email_events.pop(email, None)
        return None

    def _prune_email(self, email: str, now: float) -> deque[float]:
        events = self._email_events[email]
        threshold = now - self.window_seconds
        while events and events[0] < threshold:
            events.popleft()
        if not events:
            self._email_events.pop(email, None)
            return deque()
        return events

    def _sweep(self, now: float) -> None:
        if now < self._next_sweep:
            return
        super()._sweep(now)
        for key, until in list(self._blocked.items()):
            if until <= now:
                self._blocked.pop(key, None)
                self._events.pop(key, None)
        for email, until in list(self._email_blocked.items()):
            if until <= now:
                self._email_blocked.pop(email, None)
                self._email_events.pop(email, None)
        for email in list(self._email_events):
            self._prune_email(email, now)

    def _enforce_cap(self) -> None:
        super()._enforce_cap()
        self._cap(self._email_events)
        for key in list(self._blocked):
            if key not in self._events:
                self._blocked.pop(key, None)
        for email in list(self._email_blocked):
            if email not in self._email_events:
                self._email_blocked.pop(email, None)

    def retry_after(self, email: str, ip: str, *, now: float | None = None) -> int | None:
        """Секунды до конца блокировки или `None`, если вход разрешён."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        key = (email, ip)
        pair_until = self._block_until(key, current)
        email_until = self._email_block_until(email, current)
        if pair_until is None and email_until is None:
            self._prune(key, current)
            self._prune_email(email, current)
            return None
        until = max(value for value in (pair_until, email_until) if value is not None)
        return max(1, math.ceil(until - current))

    def register_failure(self, email: str, ip: str, *, now: float | None = None) -> None:
        """Учесть неудачную попытку; во время блокировки она игнорируется."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        key = (email, ip)
        if (
            self._block_until(key, current) is not None
            or self._email_block_until(email, current) is not None
        ):
            return
        failures = self._prune(key, current)
        failures.append(current)
        while len(failures) > self.max_failures:
            failures.popleft()
        self._events[key] = failures
        email_failures = self._prune_email(email, current)
        email_failures.append(current)
        while len(email_failures) > self.max_email_failures:
            email_failures.popleft()
        self._email_events[email] = email_failures
        if len(failures) >= self.max_failures:
            self._blocked[key] = current + self.block_seconds
        if len(email_failures) >= self.max_email_failures:
            self._email_blocked[email] = current + self.email_block_seconds
        self._enforce_cap()

    def reset(self, email: str, ip: str) -> None:
        """Успешный вход очищает счётчики пары и email."""
        key = (email, ip)
        self._blocked.pop(key, None)
        self._events.pop(key, None)
        self._email_blocked.pop(email, None)
        self._email_events.pop(email, None)

    def clear(self) -> None:
        super().clear()
        self._blocked.clear()
        self._email_blocked.clear()
        self._email_events.clear()


class RegistrationThrottle(_SlidingWindow):
    """Скользящее окно регистраций по IP: 10 попыток за 15 минут."""

    def __init__(
        self,
        *,
        max_attempts: int = REGISTRATION_MAX_ATTEMPTS,
        window_seconds: float = REGISTRATION_WINDOW_SECONDS,
        max_keys: int = MAX_KEYS,
    ) -> None:
        super().__init__(window_seconds=window_seconds, max_keys=max_keys)
        self.max_attempts = max_attempts

    def retry_after(self, ip: str, *, now: float | None = None) -> int | None:
        """Секунды до снятия лимита или `None`, если регистрация разрешена."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        attempts = self._prune(ip, current)
        if len(attempts) < self.max_attempts:
            return None
        remaining = attempts[0] + self.window_seconds - current
        return max(1, math.ceil(remaining))

    def register_attempt(self, ip: str, *, now: float | None = None) -> None:
        """Учесть разрешённую попытку регистрации; отклонённые не записываются."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        attempts = self._prune(ip, current)
        attempts.append(current)
        while len(attempts) > self.max_attempts:
            attempts.popleft()
        self._events[ip] = attempts
        self._enforce_cap()


class PasswordChangeThrottle(_SlidingWindow):
    """Скользящее окно неверных текущих паролей по id пользователя."""

    def __init__(
        self,
        *,
        max_failures: int = PASSWORD_CHANGE_MAX_FAILURES,
        window_seconds: float = PASSWORD_CHANGE_WINDOW_SECONDS,
        max_keys: int = MAX_KEYS,
    ) -> None:
        super().__init__(window_seconds=window_seconds, max_keys=max_keys)
        self.max_failures = max_failures

    def retry_after(self, user_id: str, *, now: float | None = None) -> int | None:
        """Секунды до снятия лимита или `None`, если смена разрешена."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        failures = self._prune(user_id, current)
        if len(failures) < self.max_failures:
            return None
        remaining = failures[0] + self.window_seconds - current
        return max(1, math.ceil(remaining))

    def register_failure(self, user_id: str, *, now: float | None = None) -> None:
        """Учесть неверный текущий пароль."""
        current = time.monotonic() if now is None else now
        self._sweep(current)
        failures = self._prune(user_id, current)
        failures.append(current)
        while len(failures) > self.max_failures:
            failures.popleft()
        self._events[user_id] = failures
        self._enforce_cap()

    def reset(self, user_id: str) -> None:
        """Успешная смена пароля очищает счётчик пользователя."""
        self._events.pop(user_id, None)


_login_throttle = LoginThrottle()
_registration_throttle = RegistrationThrottle()
_password_change_throttle = PasswordChangeThrottle()


def get_login_throttle() -> LoginThrottle:
    """Общий счётчик входа процесса."""
    return _login_throttle


def get_registration_throttle() -> RegistrationThrottle:
    """Общий счётчик регистрации процесса."""
    return _registration_throttle


def get_password_change_throttle() -> PasswordChangeThrottle:
    """Общий счётчик неудачных смен пароля процесса."""
    return _password_change_throttle
