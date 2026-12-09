# Tasks

## 1. Кастомный индикатор прокрутки многострочного поля

- [x] 1.1 Скрыть нативную прокрутку и добавить кастомный индикатор:
  - `app/web/static/app.css`: скрытие нативной прокрутки
    `.composer-field.multiline textarea` (`scrollbar-width: none`,
    `::-webkit-scrollbar { width: 0 }`); стили `.scroll-indicator` (5px, скруглён,
    фон `--brand-solid` — цвет кнопки отправки, по умолчанию скрыт, `.visible`
    показывает); переменная `--scrollbar-thumb` удалена как неиспользуемая.
  - `app/web/templates/chat.html`: элемент `<div class="scroll-indicator"
    id="scroll-indicator">` внутри `.composer-field`.
  - `app/web/static/chat.js`: `updateScrollIndicator()` — высота ползунка по видимой
    доле содержимого (минимум 24px), положение по скроллу, отступ 10px сверху и
    50px снизу от поля; вызов из `autosize()` и по событию `scroll` поля.
  Проверка: `node --check app/web/static/chat.js` — синтаксис OK.
- [x] 1.2 `tests/test_web_chat.py`: индикатор в разметке (`id="scroll-indicator"`);
  в CSS — `.scroll-indicator`, `scrollbar-width: none`, цвет `--brand-solid`.
  Проверка: `uv run python -m pytest tests/test_web_chat.py` зелёный.

## 2. Итоговая проверка

- [x] 2.1 Прогнать `uv run python -m pytest`,
  `uv run python -m ruff check app tests scripts eval`,
  `node --check app/web/static/chat.js`,
  `openspec validate refine-composer-scrollbar --strict` — всё зелёное.
- [x] 2.2 Визуальный обход сценариев дельты: многострочное поле с прокруткой
  (светлая/тёмная темы); индикатор отступает 10px от верха и 50px от низа поля и
  не выступает за скруглённые углы; цвет индикатора совпадает с кнопкой отправки;
  положение индикатора меняется при прокрутке; однострочное поле — индикатора нет.
  Визуальная проверка выполнена пользователем на стенде после пересборки.

## Workflow follow-up

- Прогнать ревью-субагента `reviewer` по правилам AGENTS.md до объявления
  завершения.
- После приёмки заархивировать изменение (`openspec archive refine-composer-scrollbar`),
  слив дельту `web-chat` в основную спеку.