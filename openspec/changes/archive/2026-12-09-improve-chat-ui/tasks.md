# Tasks

## 1. Тёмная тема

- [x] 1.1 `app/web/static/app.css`: переменные светлой и тёмной темы
  (`:root[data-theme="dark"]`), контраст текста не ниже 4.5:1
- [x] 1.2 `app/web/templates/base.html`: `color-scheme: light dark` и подключение
  `theme.js` в `<head>` до стилей (без вспышки)
- [x] 1.3 `app/web/static/theme.js`: чтение/запись `localStorage`, фолбэк на
  `prefers-color-scheme`, переключение темы
- [x] 1.4 `app/web/templates/chat.html`: кнопка-переключатель слева от кнопки
  сворачивания, иконки луны/солнца

## 2. Свёрнутое меню

- [x] 2.1 `app/web/static/app.css`: в `sidebar collapsed` скрыть `.new-chat` целиком,
  оставить переключатель темы и кнопку разворачивания

## 3. Автопрокрутка

- [x] 3.1 `app/web/static/chat.js`: прокрутка страницы (а не `.messages`) к новому
  сообщению после отправки; следование за потоком у конца ленты; пауза, если
  пользователь ушёл выше

## 4. Проверка

- [x] 4.1 `node --check app/web/static/chat.js && node --check app/web/static/theme.js`
- [x] 4.2 `uv run python -m ruff check app tests scripts eval`
- [x] 4.3 `uv run python -m pytest tests/test_web_chat.py tests/test_security_headers.py`
- [x] 4.4 `openspec validate improve-chat-ui --strict`
