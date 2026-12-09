# Tasks

## 1. Свёрнутое меню без кнопки темы

- [x] 1.1 `app/web/static/app.css`: в медиа-запросе `min-width: 769px` добавить
  правило `.sidebar.collapsed .theme-toggle { display: none; }`. Проверка:
  ручное наблюдение в браузере на широком экране — в свёрнутом меню в шапке
  остаётся только кнопка разворачивания, в развёрнутом кнопка темы работает.
- [x] 1.2 `tests/test_web_chat.py`: проверка, что отдаваемый `app.css` содержит
  правило скрытия кнопки темы в свёрнутом меню. Проверка:
  `uv run python -m pytest tests/test_web_chat.py` зелёный.

## 2. Иконки лайк/дизлайк под ответами

- [x] 2.1 `app/web/static/chat.js` (`renderRating`): заменить текстовые надписи
  «Лайк»/«Дизлайк» на inline SVG-иконки «палец вверх»/«палец вниз», сохранив
  `aria-label`, `aria-pressed` и обработчики оценки. Проверка:
  `node --check app/web/static/chat.js` и
  `uv run python -m pytest tests/test_ratings.py` зелёный.
- [x] 2.2 `tests/test_ratings.py`: добавить проверку markup иконок в скрипте
  (aria-label «Лайк»/«Дизлайк» и SVG). Проверка:
  `uv run python -m pytest tests/test_ratings.py` зелёный.
- [x] 2.3 `app/web/static/app.css`: оформление `.rating-button` под иконки
  (центрирование, размер иконки 16–18px, заливка активного состояния
  `fill: currentColor`). Проверка: ручное наблюдение в светлой и тёмной теме —
  активное/неактивное состояния различимы, фокус-кольцо на месте.

## 3. Кнопка отправки внутри поля ввода

- [x] 3.1 `app/web/templates/chat.html`: обернуть `textarea#question` и кнопку в
  `.composer-field`; `#send-button` — круглая, `type="button"`, с SVG-иконками
  стрелки вверх и квадрата; удалить `#stop-button`. Проверка: обновлённый
  `tests/test_web_chat.py` (кнопка внутри `.composer-field`, `stop-button`
  отсутствует) — `uv run python -m pytest tests/test_web_chat.py` зелёный.
- [x] 3.2 `app/web/static/chat.js`: одна кнопка вместо пары send/stop — обработчик
  клика: при `state.busy` вызывает `stopGeneration()`, иначе
  `composer.requestSubmit()`; `setBusy` переключает `aria-label` («Отправить
  вопрос» / «Остановить генерацию») и `disabled` (только при `limitReached`);
  удалить `els.stop` и его обработчик; в `autosize()` определять многострочность
  (класс `multiline` на `.composer-field` — кнопка привязывается к низу поля). Проверка: `node --check app/web/static/chat.js`
  и ручной сценарий: отправка, остановка во время генерации, лимит чата,
  `Enter` во время генерации не отправляет.
- [x] 3.3 `app/web/static/app.css`: раскладка `.composer-field` (относительный
  контейнер, абсолютная круглая кнопка справа: по центру высоты при одной строке,
  класс `multiline` привязывает её к низу при нескольких; `padding-right` у
  textarea ~52px) и состояние остановки через `.composer.generating` (серый
  фон, иконка квадрата). Проверка: ручное наблюдение в обеих темах и при ширине
  375px — текст не заходит под кнопку, автовысота поля сохранена.

## 4. Итоговая проверка

- [x] 4.1 Прогнать `uv run python -m pytest`,
  `uv run python -m ruff check app tests scripts eval`,
  `node --check app/web/static/chat.js`, `openspec validate refine-chat-ui --strict`
  — всё зелёное.
- [x] 4.2 Ручной обход сценариев дельты: свёрнутое меню без кнопки темы; иконки
  оценок (лайк/дизлайк, комментарий, восстановление после перезагрузки);
  отправка/остановка через одну кнопку; светлая и тёмная темы. Выполнен
  пользователем самостоятельно (итерации по позиции кнопки доведены до
  `top: 45%` / `bottom: 12.5px`).

## Workflow follow-up

- Прогнать ревью-субагента `reviewer` по правилам AGENTS.md до объявления
  завершения.
- После приёмки заархивировать изменение (`openspec archive refine-chat-ui`),
  слив дельту `web-chat` в основную спеку.