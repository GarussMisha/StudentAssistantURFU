"""Троттлинг: пороги входа и регистрации, сброс, окно и уборка словаря."""

from app.services.throttle import LoginThrottle, PasswordChangeThrottle, RegistrationThrottle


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

    # Блокировка отсчитывается от пятой неудачи (now + 4) и длится 15 минут.
    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=now + 903) is not None
    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=now + 905) is None


def test_block_lasts_full_window_for_spread_failures():
    throttle = LoginThrottle()
    for at in (0.0, 224.0, 449.0, 674.0, 899.0):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=at)

    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=1798.0) is not None
    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=1799.0) is None


def test_failure_during_block_does_not_extend_block():
    throttle = LoginThrottle()
    for attempt in range(5):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=1000.0 + attempt)
    before = throttle.retry_after("user@urfu.ru", "127.0.0.1", now=1005.0)

    throttle.register_failure("user@urfu.ru", "127.0.0.1", now=1500.0)

    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=1005.0) == before


def test_email_limit_blocks_across_ips():
    throttle = LoginThrottle(max_email_failures=3)
    for attempt in range(3):
        throttle.register_failure("user@urfu.ru", f"10.0.0.{attempt + 1}", now=1000.0 + attempt)

    assert throttle.retry_after("user@urfu.ru", "10.0.0.9", now=1004.0) is not None
    assert throttle.retry_after("other@urfu.ru", "10.0.0.9", now=1004.0) is None


def test_email_block_expires_after_window():
    throttle = LoginThrottle(max_email_failures=3)
    for attempt in range(3):
        throttle.register_failure("user@urfu.ru", f"10.0.0.{attempt + 1}", now=1000.0 + attempt)

    assert throttle.retry_after("user@urfu.ru", "10.0.0.9", now=1903.0) is None


def test_email_block_does_not_extend():
    throttle = LoginThrottle(max_email_failures=3)
    for attempt in range(3):
        throttle.register_failure("user@urfu.ru", f"10.0.0.{attempt + 1}", now=1000.0 + attempt)
    before = throttle.retry_after("user@urfu.ru", "10.0.0.9", now=1004.0)

    throttle.register_failure("user@urfu.ru", "10.0.0.9", now=1500.0)

    assert throttle.retry_after("user@urfu.ru", "10.0.0.9", now=1004.0) == before


def test_success_resets_email_counter():
    throttle = LoginThrottle(max_email_failures=3)
    for attempt in range(2):
        throttle.register_failure("user@urfu.ru", f"10.0.0.{attempt + 1}", now=1000.0 + attempt)
    throttle.reset("user@urfu.ru", "10.0.0.1")

    for attempt in range(2):
        throttle.register_failure("user@urfu.ru", f"10.0.0.{attempt + 3}", now=1010.0 + attempt)

    assert throttle.retry_after("user@urfu.ru", "10.0.0.9", now=1012.0) is None


def test_pair_limit_blocks_before_email_limit():
    throttle = LoginThrottle(max_failures=2, max_email_failures=10)
    for attempt in range(2):
        throttle.register_failure("user@urfu.ru", "127.0.0.1", now=1000.0 + attempt)

    assert throttle.retry_after("user@urfu.ru", "127.0.0.1", now=1002.0) is not None
    assert throttle.retry_after("user@urfu.ru", "10.0.0.9", now=1002.0) is None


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


def test_sweep_drops_expired_keys():
    throttle = LoginThrottle()
    throttle.register_failure("old@urfu.ru", "127.0.0.1", now=0.0)
    throttle.register_failure("new@urfu.ru", "127.0.0.1", now=1000.0)

    assert ("old@urfu.ru", "127.0.0.1") not in throttle._events
    assert ("new@urfu.ru", "127.0.0.1") in throttle._events


def test_max_keys_evicts_oldest():
    throttle = LoginThrottle(max_keys=2)
    throttle.register_failure("first@urfu.ru", "127.0.0.1", now=1.0)
    throttle.register_failure("second@urfu.ru", "127.0.0.1", now=2.0)
    throttle.register_failure("third@urfu.ru", "127.0.0.1", now=3.0)

    assert len(throttle._events) == 2
    assert ("first@urfu.ru", "127.0.0.1") not in throttle._events
    assert ("third@urfu.ru", "127.0.0.1") in throttle._events


def test_registration_default_threshold_is_ten_attempts():
    throttle = RegistrationThrottle()
    now = 1000.0

    for attempt in range(10):
        assert throttle.retry_after("127.0.0.1", now=now + attempt) is None
        throttle.register_attempt("127.0.0.1", now=now + attempt)

    retry = throttle.retry_after("127.0.0.1", now=now + 10)
    assert retry is not None
    assert 0 < retry <= 15 * 60


def test_registration_other_ip_is_not_limited():
    throttle = RegistrationThrottle(max_attempts=2)
    now = 1000.0
    for attempt in range(2):
        throttle.register_attempt("127.0.0.1", now=now + attempt)

    assert throttle.retry_after("127.0.0.1", now=now + 2) is not None
    assert throttle.retry_after("10.0.0.2", now=now + 2) is None


def test_registration_window_frees_up():
    throttle = RegistrationThrottle(max_attempts=2)
    now = 1000.0
    for attempt in range(2):
        throttle.register_attempt("127.0.0.1", now=now + attempt)

    assert throttle.retry_after("127.0.0.1", now=now + 901) is None


def test_registration_rejected_attempts_do_not_extend_window():
    throttle = RegistrationThrottle(max_attempts=2)
    now = 1000.0
    for attempt in range(2):
        throttle.register_attempt("127.0.0.1", now=now + attempt)

    first = throttle.retry_after("127.0.0.1", now=now + 2)
    later = throttle.retry_after("127.0.0.1", now=now + 100)

    assert first is not None
    assert later is not None
    assert later < first
    assert throttle.retry_after("127.0.0.1", now=now + 901) is None


def test_password_change_blocks_after_five_failures():
    throttle = PasswordChangeThrottle()
    now = 1000.0
    for attempt in range(5):
        assert throttle.retry_after("42", now=now + attempt) is None
        throttle.register_failure("42", now=now + attempt)

    retry = throttle.retry_after("42", now=now + 5)
    assert retry is not None
    assert 0 < retry <= 15 * 60
    assert throttle.retry_after("43", now=now + 5) is None


def test_password_change_reset_and_window_expiry():
    throttle = PasswordChangeThrottle()
    now = 1000.0
    for attempt in range(4):
        throttle.register_failure("42", now=now + attempt)
    throttle.reset("42")
    for attempt in range(4):
        throttle.register_failure("42", now=now + 10 + attempt)

    assert throttle.retry_after("42", now=now + 20) is None
    for attempt in range(5):
        throttle.register_failure("43", now=now + 100 + attempt)

    assert throttle.retry_after("43", now=now + 1900) is None
