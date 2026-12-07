# Tasks

## 1. Троттлинг входа и регистрации

- [x] 1.1 Реализовать `RegistrationThrottle` (скользящее окно по IP, 10 попыток за 15 минут, `retry_after`, отклонённые попытки окно не продлевают) и синглтон `get_registration_throttle()`; покрыть тестами порога, другого IP и освобождения окна; проверить `uv run python -m pytest tests/test_throttle.py -q`.
- [x] 1.2 Перестроить `AuthService.login`: при активной блокировке сразу `TooManyAttempts` без поиска пользователя, проверки пароля и записи неудачи; покрыть тестом, что повторные попытки не сдвигают конец блока; проверить `uv run python -m pytest tests/test_auth_service.py -q`.

## 2. Регистрация: лимит и согласие

- [x] 2.1 Подключить `RegistrationThrottle` к `POST /auth/register`: проверка лимита до вызова сервиса, ответ `429` в той же HTML-форме с `Retry-After`; покрыть тестами превышения лимита, другого IP и успешной регистрации в пределах лимита; проверить `uv run python -m pytest tests/test_api_auth.py tests/test_auth_pages.py -q`.
- [x] 2.2 Принимать согласие только по ожидаемому значению (`consent == "on"`), пустую строку и прочие значения отклонять; покрыть тестами в `tests/test_auth_pages.py`; проверить `uv run python -m pytest tests/test_auth_pages.py -q`.
- [x] 2.3 Выполнять `verify_dummy_password(password)` на ветке занятого email; покрыть тестом, что при дубле вызывается фиктивная проверка, а ошибка остаётся полевой; проверить `uv run python -m pytest tests/test_auth_service.py -q`.

## 3. Документация и приёмка

- [x] 3.1 Обновить `docs/research/07-accounts-and-security.md` (FR-1: строгое согласие, фиктивная проверка при дубле, лимит регистрации; FR-6: ранний `429` без проверки пароля и без продления) и сверить формулировки со спекой; проверить `openspec validate harden-auth-abuse-protection --strict`.
- [x] 3.2 Отметить в `docs/review-action-plan.md` пункты 1, 3, 4, 18, 24 с ссылкой на изменение и коммит; проверить, что «Сделано» заполнено у каждого.
- [x] 3.3 Прогнать `uv run python -m pytest -q` и `uv run python -m ruff check app tests`; исправить все ошибки.

## Workflow follow-up

- Провести финальное ревью субагентом `reviewer` и закрыть 🔴-находки.
- Синхронизировать дельту `user-accounts` с основной спекой и заархивировать изменение.
- Закоммитить изменение отдельным коммитом.
