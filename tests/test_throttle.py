"""Троттлинг входа: порог, сброс и независимость пар `email+IP`."""

from app.services.throttle import LoginThrottle


def test_threshold_blocks_and_returns_retry_after():
    throttle = LoginThrottle()
    now = 1000.0

    for attempt in range(5):
        assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=now + attempt) is None
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=now + attempt)

    retry = throttle.retry_after("user@urfu.ru", "127.0.0.1", now=now + 5)
    assert retry is not None
    assert 0 < retry <= 15 * 60


def test_block_expires_after_window():
    throttle = LoginThrottle()
    now = 1000.0
    for attempt in range(5):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=now + attempt)

    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=now + 901) is None


def test_success_resets_counter():
    throttle = LoginThrottle()
    now = 1000.0
    for attempt in range(4):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=now + attempt)

    throttle.reset("user@urfu.ru", "127.0.0.1")
    for attempt in range(4):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=now + 10 + attempt)

    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=now + 20) is None


def test_other_email_or_ip_is_not_blocked():
    throttle = LoginThrottle()
    now = 1000.0
    for attempt in range(5):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=now + attempt)

    assert throttle.retry_after("other@urfu.ru", "127.0.0.1", now=now + 5) is None
    assert throttle.retry_after("user@urfu.ru", "10.0.0.2", now=now + 5) is None
