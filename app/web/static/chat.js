(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const state = {
    chatId: null,
    chats: [],
    busy: false,
    limitReached: false,
    stopping: false,
    controller: null,
    metaWaiter: null,
    currentQuestion: "",
    currentAssistant: null,
    currentSources: [],
    rawByMessage: new Map(),
    loadToken: 0,
    oldestSeq: null,
    historyHasMore: false,
    historyLoading: false,
    historyButton: null,
    pendingDelete: null,
    deleteInFlight: false,
    deleteReturnFocus: null,
  };

  const els = {
    app: $("#app"),
    sidebar: $("#sidebar"),
    overlay: $("#menu-overlay"),
    menuToggle: $("#menu-toggle"),
    menuCollapse: $("#menu-collapse"),
    newChat: $("#new-chat"),
    chatList: $("#chat-list"),
    messages: $("#messages"),
    startScreen: $("#start-screen"),
    composer: $("#composer"),
    field: $(".composer-field"),
    question: $("#question"),
    send: $("#send-button"),
    scrollIndicator: $("#scroll-indicator"),
    limit: $("#limit-notice"),
    limitNewChat: $("#limit-new-chat"),
    heading: $("#chat-heading-title"),
    kbBanner: $("#kb-banner"),
    toasts: $("#toast-container"),
    deleteModal: $("#delete-chat-modal"),
    deleteChatName: $("#delete-chat-name"),
    deleteConfirm: $("#delete-chat-confirm"),
  };

  const startScreenHtml = els.startScreen ? els.startScreen.outerHTML : "";
  const timezone = document.body.dataset.timezone || "Asia/Yekaterinburg";

  class HttpError extends Error {
    constructor(message, status, code) {
      super(message);
      this.name = "HttpError";
      this.status = status;
      this.code = code;
    }
  }

  function showToast(message, kind = "error") {
    const toast = document.createElement("div");
    toast.className = `toast ${kind}`;
    toast.setAttribute("role", "status");
    toast.textContent = message;
    els.toasts.append(toast);
    window.setTimeout(() => toast.remove(), 5000);
  }

  function setBusy(busy) {
    state.busy = busy;
    // Во время генерации кнопка не блокируется: она превращается в кнопку остановки.
    els.send.disabled = state.limitReached;
    els.send.setAttribute("aria-label", busy ? "Остановить генерацию" : "Отправить вопрос");
    els.composer.classList.toggle("generating", busy);
  }

  function setLimitReached() {
    state.limitReached = true;
    els.limit.hidden = false;
    els.send.disabled = true;
  }

  function resetLimit() {
    state.limitReached = false;
    els.limit.hidden = true;
    els.send.disabled = false;
  }

  // Высота поля одной строки: запоминается при первом autosize, дальше по
  // ней определяем многострочность (кнопка отправки привязывается к низу поля).
  let singleLineHeight = 0;

  function autosize() {
    els.question.style.height = "auto";
    els.question.style.height = `${Math.min(els.question.scrollHeight, 200)}px`;
    if (!singleLineHeight) {
      singleLineHeight = els.question.scrollHeight;
    }
    els.field.classList.toggle("multiline", els.question.scrollHeight > singleLineHeight + 2);
    updateScrollIndicator();
  }

  // Кастомный индикатор прокрутки многострочного поля. Нативную прокрутку скрываем
  // (её полоса всегда на всю высоту поля), а этот ползунок рисуем с отступом 10px
  // сверху и 50px снизу от поля (снизу — чтобы индикатор не доходил до кнопки
  // отправки). Высота — по видимой доле содержимого, положение — по текущему скроллу.
  const SCROLL_INSET_TOP = 10;
  const SCROLL_INSET_BOTTOM = 50;
  const SCROLL_THUMB_MIN = 24;

  function updateScrollIndicator() {
    const ta = els.question;
    const indicator = els.scrollIndicator;
    if (!indicator) return;
    const scrollHeight = ta.scrollHeight;
    const clientHeight = ta.clientHeight;
    // Прокрутки нет (контент помещается) — индикатор скрыт.
    if (scrollHeight <= clientHeight + 1) {
      indicator.classList.remove("visible");
      return;
    }
    const trackHeight = Math.max(
      0,
      els.field.clientHeight - SCROLL_INSET_TOP - SCROLL_INSET_BOTTOM,
    );
    const scrollRange = scrollHeight - clientHeight;
    let thumbHeight = Math.round((clientHeight / scrollHeight) * trackHeight);
    thumbHeight = Math.min(Math.max(thumbHeight, SCROLL_THUMB_MIN), trackHeight);
    const travel = Math.max(0, trackHeight - thumbHeight);
    const top = SCROLL_INSET_TOP + (ta.scrollTop / scrollRange) * travel;
    indicator.style.height = `${thumbHeight}px`;
    indicator.style.top = `${top}px`;
    indicator.classList.add("visible");
  }

  function closeDrawer() {
    els.sidebar.classList.remove("open");
    els.overlay.hidden = true;
    els.menuToggle?.setAttribute("aria-expanded", "false");
    document.body.classList.remove("drawer-open");
  }

  function openDrawer() {
    els.sidebar.classList.add("open");
    els.overlay.hidden = false;
    els.menuToggle?.setAttribute("aria-expanded", "true");
    document.body.classList.add("drawer-open");
  }

  function applyCollapse(collapsed) {
    els.sidebar.classList.toggle("collapsed", collapsed);
    els.app.classList.toggle("sidebar-collapsed", collapsed);
    if (els.menuCollapse) {
      els.menuCollapse.textContent = collapsed ? "›" : "‹";
      els.menuCollapse.setAttribute("aria-label", collapsed ? "Развернуть меню" : "Свернуть меню");
      els.menuCollapse.title = collapsed ? "Развернуть меню" : "Свернуть меню";
    }
  }

  function toggleCollapse() {
    const collapsed = !els.sidebar.classList.contains("collapsed");
    applyCollapse(collapsed);
    try {
      localStorage.setItem("sidebarCollapsed", collapsed ? "1" : "0");
    } catch (_) {}
  }

  function restoreCollapse() {
    try {
      applyCollapse(localStorage.getItem("sidebarCollapsed") === "1");
    } catch (_) {}
  }

  async function readJsonError(response) {
    try {
      const data = await response.json();
      return new HttpError(
        data?.error?.message || "Не удалось выполнить запрос",
        response.status,
        data?.error?.code || "http_error",
      );
    } catch (_) {
      return new HttpError("Не удалось выполнить запрос", response.status, "http_error");
    }
  }

  function csrfToken() {
    return $('meta[name="csrf-token"]')?.content || "";
  }

  function redirectToAuth() {
    const next = `${window.location.pathname}${window.location.search}`;
    window.location.href = `/auth?next=${encodeURIComponent(next)}`;
  }

  function handleUnauthorized(response) {
    if (response.status === 401) {
      redirectToAuth();
      return true;
    }
    return false;
  }

  function localDayKey(value) {
    const parts = new Intl.DateTimeFormat("en-CA", {
      timeZone: timezone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
    }).formatToParts(new Date(value));
    const get = (type) => parts.find((part) => part.type === type)?.value || "01";
    return `${get("year")}-${get("month")}-${get("day")}`;
  }

  function shiftKey(key, days) {
    const [year, month, day] = key.split("-").map(Number);
    const shifted = new Date(Date.UTC(year, month - 1, day + days));
    return shifted.toISOString().slice(0, 10);
  }

  function weekStartKey(todayKey) {
    const [year, month, day] = todayKey.split("-").map(Number);
    const weekday = new Date(Date.UTC(year, month - 1, day)).getUTCDay();
    return shiftKey(todayKey, -((weekday || 7) - 1));
  }

  function groupChats(chats) {
    const today = localDayKey(new Date());
    const yesterday = shiftKey(today, -1);
    const weekStart = weekStartKey(today);
    const month = today.slice(0, 7);
    const groups = new Map([
      ["Сегодня", []],
      ["Вчера", []],
      ["На этой неделе", []],
      ["В этом месяце", []],
      ["Ранее", []],
    ]);
    chats.forEach((chat) => {
      const key = localDayKey(chat.updated_at);
      let label = "Ранее";
      if (key === today) label = "Сегодня";
      else if (key === yesterday) label = "Вчера";
      else if (key >= weekStart) label = "На этой неделе";
      else if (key.slice(0, 7) === month) label = "В этом месяце";
      groups.get(label).push(chat);
    });
    return groups;
  }

  // Меню действий с чатом — портал в body: внутри .chat-list его обрезает
  // overflow-y: auto. Открыто не более одного меню.
  let chatMenuEl = null;
  let chatMenuChatId = null;
  let chatMenuTrigger = null;

  function closeChatMenu({ restoreFocus = false } = {}) {
    if (!chatMenuEl) return;
    const menu = chatMenuEl;
    const trigger = chatMenuTrigger;
    // Сбрасываем ссылки до удаления узла: при remove() браузер синхронно шлёт
    // focusout, и реентерапевтический closeChatMenu не должен трогать меню дважды.
    chatMenuEl = null;
    chatMenuChatId = null;
    chatMenuTrigger = null;
    if (trigger) {
      trigger.setAttribute("aria-expanded", "false");
      trigger.removeAttribute("aria-controls");
    }
    if (menu.parentNode) menu.parentNode.removeChild(menu);
    if (restoreFocus && trigger && trigger.isConnected) trigger.focus();
  }

  function openChatMenu(chat, trigger) {
    if (chatMenuChatId === chat.id && chatMenuTrigger === trigger) {
      closeChatMenu({ restoreFocus: true });
      return;
    }
    closeChatMenu();
    const menu = document.createElement("div");
    menu.className = "chat-menu";
    menu.id = "chat-actions-menu";
    menu.setAttribute("role", "menu");
    const item = document.createElement("button");
    item.type = "button";
    item.className = "chat-menu-item";
    item.setAttribute("role", "menuitem");
    item.textContent = "Удалить чат";
    item.addEventListener("click", () => {
      closeChatMenu();
      requestDeleteChat(chat, trigger);
    });
    menu.addEventListener("keydown", (event) => {
      const items = Array.from(menu.querySelectorAll('[role="menuitem"]'));
      if (!items.length) return;
      const index = items.indexOf(document.activeElement);
      if (event.key === "ArrowDown") {
        event.preventDefault();
        items[index < 0 ? 0 : (index + 1) % items.length].focus();
      } else if (event.key === "ArrowUp") {
        event.preventDefault();
        items[index <= 0 ? items.length - 1 : index - 1].focus();
      } else if (event.key === "Home") {
        event.preventDefault();
        items[0].focus();
      } else if (event.key === "End") {
        event.preventDefault();
        items[items.length - 1].focus();
      } else if (event.key === "Tab") {
        // Возвращаем фокус на «⋯» до штатного перехода по Tab.
        closeChatMenu({ restoreFocus: true });
      }
    });
    menu.addEventListener("focusout", (event) => {
      if (!menu.isConnected) return;
      if (!menu.contains(event.relatedTarget)) closeChatMenu();
    });
    menu.append(item);
    document.body.append(menu);
    chatMenuEl = menu;
    chatMenuChatId = chat.id;
    chatMenuTrigger = trigger;
    trigger.setAttribute("aria-expanded", "true");
    trigger.setAttribute("aria-controls", menu.id);

    const rect = trigger.getBoundingClientRect();
    const menuRect = menu.getBoundingClientRect();
    const gap = 6;
    const margin = 8;
    let top = rect.bottom + gap;
    if (top + menuRect.height > window.innerHeight - margin) {
      top = Math.max(margin, rect.top - gap - menuRect.height);
    }
    let left = rect.right - menuRect.width;
    left = Math.min(Math.max(margin, left), window.innerWidth - menuRect.width - margin);
    menu.style.top = `${Math.round(top)}px`;
    menu.style.left = `${Math.round(left)}px`;
    item.focus({ preventScroll: true });
  }

  function buildChatRow(chat) {
    const active = chat.id === state.chatId;
    const row = document.createElement("div");
    row.className = `chat-row${active ? " active" : ""}`;
    row.dataset.chatId = String(chat.id);

    const button = document.createElement("button");
    button.type = "button";
    button.className = `chat-item${active ? " active" : ""}`;
    if (active) button.setAttribute("aria-current", "page");
    button.textContent = chat.title;
    button.dataset.chatId = String(chat.id);
    button.title = chat.title;
    button.addEventListener("click", () => openChat(chat.id));

    const menuButton = document.createElement("button");
    menuButton.type = "button";
    menuButton.className = "chat-menu-button";
    menuButton.textContent = "⋯";
    menuButton.setAttribute("aria-label", `Действия с чатом: ${chat.title}`);
    menuButton.setAttribute("aria-haspopup", "menu");
    menuButton.setAttribute("aria-expanded", "false");
    menuButton.dataset.chatId = String(chat.id);
    menuButton.addEventListener("click", () => openChatMenu(chat, menuButton));

    row.append(button, menuButton);
    return row;
  }

  function restoreMenuFocusAfterRender(menuChatId) {
    if (menuChatId === null) return;
    const buttons = Array.from(els.chatList.querySelectorAll(".chat-menu-button"));
    const target = buttons.find((button) => button.dataset.chatId === String(menuChatId));
    (target || els.chatList.querySelector(".chat-item") || els.newChat)?.focus();
  }

  function renderChats() {
    const menuChatId = chatMenuChatId;
    closeChatMenu();
    els.chatList.replaceChildren();
    if (!state.chats.length) {
      const empty = document.createElement("p");
      empty.className = "chat-empty";
      empty.textContent = "Пока нет чатов. Начните новый";
      els.chatList.append(empty);
      restoreMenuFocusAfterRender(menuChatId);
      return;
    }
    const groups = groupChats(state.chats);
    groups.forEach((items, label) => {
      if (!items.length) return;
      const title = document.createElement("div");
      title.className = "chat-group-label";
      title.textContent = label;
      els.chatList.append(title);
      items.forEach((chat) => {
        els.chatList.append(buildChatRow(chat));
      });
    });
    restoreMenuFocusAfterRender(menuChatId);
  }

  function renderChatListError() {
    closeChatMenu();
    els.chatList.replaceChildren();
    const box = document.createElement("div");
    box.className = "chat-error";
    box.textContent = "Не удалось загрузить список.";
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "link-button";
    retry.textContent = "Повторить";
    retry.addEventListener("click", loadChats);
    box.append(" ", retry);
    els.chatList.append(box);
  }

  async function loadChats() {
    try {
      const response = await fetch("/api/chats?limit=15", { credentials: "same-origin" });
      if (handleUnauthorized(response)) return;
      if (!response.ok) throw await readJsonError(response);
      const data = await response.json();
      state.chats = data.items || [];
      renderChats();
    } catch (_) {
      renderChatListError();
    }
  }

  // Прокручивается не .messages (он растягивается по высоте), а вся страница.
  let followBottom = true;

  function scrollRoot() {
    return document.scrollingElement || document.documentElement;
  }

  function isNearBottom(threshold = 140) {
    const root = scrollRoot();
    return root.scrollHeight - root.scrollTop - root.clientHeight <= threshold;
  }

  function scrollToBottom() {
    if (!followBottom) return;
    window.scrollTo({ top: scrollRoot().scrollHeight, behavior: "auto" });
  }

  function addUserBubble(text) {
    dismissStartScreen();
    const wrap = document.createElement("div");
    wrap.className = "msg user";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    bubble.textContent = text;
    wrap.append(bubble);
    els.messages.append(wrap);
    // Новое сообщение пользователя всегда показываем, даже если он читал историю выше.
    followBottom = true;
    scrollToBottom();
  }

  // ---------- Размышления модели ----------
  // Свёрнутый блок над ответом; текст — обычный (textContent), HTML не интерпретируется.

  function addReasoningBlock(parent) {
    const details = document.createElement("details");
    details.className = "reasoning";
    details.hidden = true;
    const summary = document.createElement("summary");
    summary.textContent = "Размышление модели";
    const body = document.createElement("div");
    body.className = "reasoning-text";
    details.append(summary, body);
    parent.append(details);
    return { root: details, body };
  }

  function appendReasoning(assistant, text) {
    if (!assistant.reasoning || !text) return;
    assistant.reasoning.root.hidden = false;
    assistant.reasoning.body.textContent += text;
    scrollToBottom();
  }

  // ---------- Live-Markdown: зеркалирует серверный app/web/markdown.py ----------
  // Сначала экранирование всего текста, затем разметка: вывод модели недоверенный,
  // XSS исключён по построению. После `done` серверный content_html заменяет live-рендер.

  const LIVE_RENDER_MS = 120;
  let liveRenderTimer = 0;
  let liveRenderAssistant = null;

  function escapeHtml(text) {
    return String(text)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  function safeLinkUrl(url) {
    const trimmed = String(url).trim();
    return /^(https?:\/\/|mailto:)/i.test(trimmed) ? trimmed : "#";
  }

  function applyInlineEmphasis(text) {
    return text
      .replaceAll(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replaceAll(/__([^_]+)__/g, "<strong>$1</strong>")
      .replaceAll(/\*([^*\n]+)\*/g, "<em>$1</em>")
      .replaceAll(/~~([^~]+)~~/g, "<del>$1</del>");
  }

  function inlineMarkdown(escaped) {
    // Инлайн-код и ссылки защищаем плейсхолдерами, чтобы разметка не
    // срабатывала внутри них. Ссылка уже пришла из escapeHtml, поэтому URL
    // повторно не экранируем (иначе `&` превращается в `&amp;amp;`).
    const codeSpans = [];
    const links = [];
    let text = escaped.replaceAll(/`([^`]+)`/g, (_match, code) => {
      codeSpans.push(code);
      return `\u0000${codeSpans.length - 1}\u0000`;
    });
    text = text.replaceAll(/\[([^\]]+)\]\(([^)\s]+)\)/g, (_match, linkText, url) => {
      links.push(
        `<a href="${safeLinkUrl(url)}" rel="noopener noreferrer">${applyInlineEmphasis(linkText)}</a>`,
      );
      return `\u0001${links.length - 1}\u0001`;
    });
    text = applyInlineEmphasis(text);
    text = text.replaceAll(
      /\u0001(\d+)\u0001/g,
      (_match, index) => links[Number(index)],
    );
    return text.replaceAll(
      /\u0000(\d+)\u0000/g,
      (_match, index) => `<code>${codeSpans[Number(index)]}</code>`,
    );
  }

  function isTableSeparator(line) {
    if (!line.includes("|") || !line.includes("-")) return false;
    const cells = splitTableRow(line);
    return cells.length > 0 && cells.every((cell) => /^:?-+:?$/.test(cell));
  }

  function splitTableRow(line) {
    let trimmed = line.trim();
    if (trimmed.startsWith("|")) trimmed = trimmed.slice(1);
    if (trimmed.endsWith("|")) trimmed = trimmed.slice(0, -1);
    return trimmed.split("|").map((cell) => cell.trim());
  }

  function renderTable(rows) {
    const [head, ...body] = rows;
    const headHtml = head.map((cell) => `<th>${inlineMarkdown(escapeHtml(cell))}</th>`).join("");
    const bodyHtml = body
      .map(
        (cells) =>
          `<tr>${cells.map((cell) => `<td>${inlineMarkdown(escapeHtml(cell))}</td>`).join("")}</tr>`,
      )
      .join("");
    return `<table><thead><tr>${headHtml}</tr></thead><tbody>${bodyHtml}</tbody></table>`;
  }

  function renderMarkdownLite(source) {
    const lines = String(source).split("\n");
    const out = [];
    let listType = null;
    let paragraph = [];

    const flushParagraph = () => {
      if (!paragraph.length) return;
      out.push(
        `<p>${paragraph.map((line) => inlineMarkdown(escapeHtml(line))).join("<br>")}</p>`,
      );
      paragraph = [];
    };
    const closeList = () => {
      if (!listType) return;
      out.push(`</${listType}>`);
      listType = null;
    };

    let index = 0;
    while (index < lines.length) {
      const line = lines[index];

      // Блок кода с fenced-ограждением.
      if (/^\s*```/.test(line)) {
        flushParagraph();
        closeList();
        const language = line.trim().replace(/^```/, "").trim();
        const code = [];
        index += 1;
        while (index < lines.length && !/^\s*```/.test(lines[index])) {
          code.push(lines[index]);
          index += 1;
        }
        index += 1;
        const attribute = language ? ` class="language-${escapeHtml(language)}"` : "";
        out.push(`<pre><code${attribute}>${escapeHtml(code.join("\n"))}</code></pre>`);
        continue;
      }
      if (!line.trim()) {
        flushParagraph();
        closeList();
        index += 1;
        continue;
      }
      const heading = line.match(/^(#{1,6})\s+(.*)$/);
      if (heading) {
        flushParagraph();
        closeList();
        const level = heading[1].length;
        out.push(`<h${level}>${inlineMarkdown(escapeHtml(heading[2]))}</h${level}>`);
        index += 1;
        continue;
      }
      if (/^\s*(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
        flushParagraph();
        closeList();
        out.push("<hr>");
        index += 1;
        continue;
      }
      // Таблица: строка с `|` и строка-разделитель под ней.
      if (line.includes("|") && index + 1 < lines.length && isTableSeparator(lines[index + 1])) {
        flushParagraph();
        closeList();
        const rows = [splitTableRow(line)];
        index += 2;
        while (index < lines.length && lines[index].trim() && lines[index].includes("|")) {
          rows.push(splitTableRow(lines[index]));
          index += 1;
        }
        out.push(renderTable(rows));
        continue;
      }
      if (/^\s*>/.test(line)) {
        flushParagraph();
        closeList();
        const quoted = [];
        while (index < lines.length && /^\s*>/.test(lines[index])) {
          quoted.push(lines[index].replace(/^\s*>\s?/, ""));
          index += 1;
        }
        out.push(
          `<blockquote><p>${quoted.map((item) => inlineMarkdown(escapeHtml(item))).join("<br>")}</p></blockquote>`,
        );
        continue;
      }
      const bullet = line.match(/^\s*[-*+]\s+(.*)$/);
      if (bullet) {
        flushParagraph();
        if (listType !== "ul") {
          closeList();
          out.push("<ul>");
          listType = "ul";
        }
        out.push(`<li>${inlineMarkdown(escapeHtml(bullet[1]))}</li>`);
        index += 1;
        continue;
      }
      const numbered = line.match(/^\s*\d+[.)]\s+(.*)$/);
      if (numbered) {
        flushParagraph();
        if (listType !== "ol") {
          closeList();
          out.push("<ol>");
          listType = "ol";
        }
        out.push(`<li>${inlineMarkdown(escapeHtml(numbered[1]))}</li>`);
        index += 1;
        continue;
      }
      paragraph.push(line);
      index += 1;
    }
    flushParagraph();
    closeList();
    return out.join("");
  }

  // Троттлинг live-рендера: перерисовка не чаще, чем раз LIVE_RENDER_MS.
  function queueLiveRender(assistant) {
    liveRenderAssistant = assistant;
    if (liveRenderTimer) return;
    liveRenderTimer = window.setTimeout(() => {
      liveRenderTimer = 0;
      const current = liveRenderAssistant;
      liveRenderAssistant = null;
      if (!current || !current.wrap.isConnected) return;
      if (current.rawText === current.renderedText) return;
      current.renderedText = current.rawText;
      current.content.innerHTML = renderMarkdownLite(current.rawText);
      scrollToBottom();
    }, LIVE_RENDER_MS);
  }

  function cancelLiveRender() {
    if (liveRenderTimer) window.clearTimeout(liveRenderTimer);
    liveRenderTimer = 0;
    liveRenderAssistant = null;
  }

  function addAssistantBubble() {
    dismissStartScreen();
    const wrap = document.createElement("div");
    wrap.className = "msg assistant streaming";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    const reasoning = addReasoningBlock(bubble);
    const content = document.createElement("div");
    content.className = "content";
    const typing = document.createElement("span");
    typing.className = "typing";
    typing.setAttribute("aria-label", "Генерирую ответ");
    typing.innerHTML = "<i></i><i></i><i></i>";
    bubble.append(content, typing);
    wrap.append(bubble);
    els.messages.append(wrap);
    scrollToBottom();
    return { wrap, bubble, content, typing, rawText: "", renderedText: "", reasoning };
  }

  function dismissStartScreen() {
    const start = $("#start-screen", els.messages);
    if (start) start.remove();
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      showToast("Скопировано", "ok");
    } catch (_) {
      const area = document.createElement("textarea");
      area.value = text;
      area.setAttribute("readonly", "");
      area.style.position = "fixed";
      area.style.opacity = "0";
      document.body.append(area);
      area.select();
      try {
        document.execCommand("copy");
        showToast("Скопировано", "ok");
      } finally {
        area.remove();
      }
    }
  }

  // Строка источников и сентинел не входят в «исходный Markdown ответа»
  // (web-chat): сервер вырезает их при сохранении — live-копия должна совпадать
  // с копией после перезагрузки.
  const SOURCES_LINE_RE = /^[ \t]*ИСТОЧНИКИ\s*:[^\n]*(?:\n|$)/gim;

  function cleanCopyText(text) {
    return text
      .replace(SOURCES_LINE_RE, "")
      .replaceAll("INSUFFICIENT_CONTEXT", "")
      .trim();
  }

  function addCopyButton(bubble, messageKey, rawText) {
    const actions = document.createElement("div");
    actions.className = "answer-actions";
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "answer-action";
    copy.textContent = "Скопировать";
    copy.addEventListener("click", async () => {
      await copyText(state.rawByMessage.get(messageKey) || rawText);
    });
    actions.append(copy);
    bubble.append(actions);
  }

  // Всплывашка маркера-точки: один плавающий элемент на всю страницу,
  // позиционируется фиксированно рядом с точкой. Показ — при наведении и
  // фокусе с клавиатуры; скрытие — при уходе курсора, потере фокуса,
  // скролле и ресайзе (позиция устаревает).
  let citationTooltip = null;

  function showCitationTooltip(dot) {
    if (!citationTooltip) {
      citationTooltip = document.createElement("div");
      citationTooltip.className = "citation-tooltip";
      citationTooltip.setAttribute("role", "tooltip");
      document.body.append(citationTooltip);
    }
    const tooltip = citationTooltip;
    tooltip.textContent =
      `${dot.dataset.markerNo} · ${dot.dataset.sourceTitle} · ${dot.dataset.sourceType}`;
    tooltip.hidden = false;
    const rect = dot.getBoundingClientRect();
    const tip = tooltip.getBoundingClientRect();
    const gap = 8;
    // По умолчанию сверху; если сверху мало места — снизу.
    let top = rect.top - tip.height - gap;
    if (top < 4) top = rect.bottom + gap;
    // По горизонтали — по центру точки, с клампом в пределах вьюпорта.
    let left = rect.left + rect.width / 2 - tip.width / 2;
    left = Math.min(Math.max(left, 4), window.innerWidth - tip.width - 4);
    tooltip.style.top = `${top}px`;
    tooltip.style.left = `${left}px`;
  }

  function hideCitationTooltip() {
    if (citationTooltip) citationTooltip.hidden = true;
  }

  function enhanceCitations(wrap, messageId, sources) {
    // Карта marker_no → source: маркер с источником рендерится точкой-маркером,
    // маркер без источника (невалидный номер или превышение MAX_SOURCES)
    // остаётся обычным текстом. Ключ совпадает с renderSources
    // (marker_no ?? source_no).
    const byMarker = new Map();
    (sources || []).forEach((source) => {
      const markerNo = source.marker_no ?? source.source_no;
      if (markerNo != null) byMarker.set(String(markerNo), source);
    });
    const walker = document.createTreeWalker(wrap, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        if (node.parentElement?.closest("a, code, pre")) return NodeFilter.FILTER_REJECT;
        return /\[\d{1,2}\]/.test(node.nodeValue || "")
          ? NodeFilter.FILTER_ACCEPT
          : NodeFilter.FILTER_REJECT;
      },
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    nodes.forEach((node) => {
      const fragment = document.createDocumentFragment();
      let last = 0;
      // Знак препинания сразу за маркером («… предложение [1].») переносится
      // перед ним: «… предложение. [1]» — точка-маркер встаёт после знака.
      // Переносим только серии маркеров, у которых все номера имеют источник,
      // чтобы не переписывать текст невалидных маркеров; не переносим, если
      // перед маркером уже стоит знак препинания («Пример: [1]:» не даёт
      // «Пример:: [1]») или начинается строка.
      const raw = node.nodeValue || "";
      const text = raw.replace(
        /([ \t]*)((?:\[\d{1,2}\])(?:[ \t]*\[\d{1,2}\])*)([.!?,:;])/g,
        (match, space, run, punct, offset) => {
          const numbers = run.match(/\d{1,2}/g) || [];
          if (!numbers.every((number) => byMarker.has(number))) return match;
          if (/[.!?,:;\r\n]/.test(raw[offset - 1] || "")) return match;
          return `${punct}${space}${run}`;
        },
      );
      text.replace(/\[(\d{1,2})\]/g, (match, number, offset) => {
        if (offset > last) fragment.append(text.slice(last, offset));
        const source = byMarker.get(number);
        if (source) {
          const button = document.createElement("button");
          button.type = "button";
          button.className = "citation";
          button.dataset.messageId = String(messageId);
          button.dataset.markerNo = number;
          button.dataset.sourceTitle = source.document_title || "Документ";
          button.dataset.sourceType = source.material_type || "материал";
          button.setAttribute(
            "aria-label",
            `Источник ${number}: ${button.dataset.sourceTitle} (${button.dataset.sourceType})`,
          );
          button.addEventListener("mouseenter", () => showCitationTooltip(button));
          button.addEventListener("mouseleave", hideCitationTooltip);
          button.addEventListener("focusin", () => showCitationTooltip(button));
          button.addEventListener("focusout", hideCitationTooltip);
          fragment.append(button);
        } else {
          fragment.append(match);
        }
        last = offset + match.length;
        return match;
      });
      if (last < text.length) fragment.append(text.slice(last));
      node.replaceWith(fragment);
    });
  }

  function renderSources(wrap, messageId, sources) {
    if (!sources || !sources.length) return;
    const groups = new Map();
    sources.forEach((source) => {
      const key = source.document_title || "Документ";
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(source);
    });
    const box = document.createElement("div");
    box.className = "sources";
    box.setAttribute("aria-label", "Источники ответа");
    groups.forEach((items, title) => {
      const group = document.createElement("details");
      group.className = "source-group";
      const summary = document.createElement("summary");
      summary.textContent = `${title} · ${items.length}`;
      group.append(summary);
      items.forEach((source) => {
        const markerNo = source.marker_no ?? source.source_no;
        const item = document.createElement("details");
        item.className = "source-item";
        item.id = `source-${messageId}-${markerNo}`;
        const itemSummary = document.createElement("summary");
        itemSummary.textContent = `[${markerNo}] ${source.material_type || "материал"}`;
        const meta = document.createElement("div");
        meta.className = "source-meta";
        meta.textContent = source.heading_path || title;
        const snippet = document.createElement("p");
        snippet.className = "source-snippet";
        snippet.textContent = source.snippet || "";
        item.append(itemSummary, meta, snippet);
        group.append(item);
      });
      box.append(group);
    });
    wrap.append(box);
  }

  const THUMB_UP_ICON =
    '<svg class="rating-icon" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M14 9V5a3 3 0 0 0-3-3l-4 9v11h11.28a2 2 0 0 0 2-1.7l1.38-9a2 2 0 0 0-2-2.3zM7 22H4a2 2 0 0 1-2-2v-7a2 2 0 0 1 2-2h3"/></svg>';
  const THUMB_DOWN_ICON =
    '<svg class="rating-icon" viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false"><path d="M10 15v4a3 3 0 0 0 3 3l4-9V2H5.72a2 2 0 0 0-2 1.7l-1.38 9a2 2 0 0 0 2 2.3zm7-13h2.67A2.31 2.31 0 0 1 22 4v7a2.31 2.31 0 0 1-2.33 2H17"/></svg>';

  function renderRating(wrap, message) {
    if (!message || message.role !== "assistant" || message.status === "no_reply") {
      return;
    }
    const rating = message.rating || null;
    const box = document.createElement("div");
    box.className = "rating";
    const actions = document.createElement("div");
    actions.className = "rating-actions";
    const like = document.createElement("button");
    like.type = "button";
    like.className = "rating-button";
    like.setAttribute("aria-label", "Лайк");
    like.innerHTML = THUMB_UP_ICON;
    const dislike = document.createElement("button");
    dislike.type = "button";
    dislike.className = "rating-button";
    dislike.setAttribute("aria-label", "Дизлайк");
    dislike.innerHTML = THUMB_DOWN_ICON;
    const commentBtn = document.createElement("button");
    commentBtn.type = "button";
    commentBtn.className = "secondary-button rating-comment-button";
    commentBtn.textContent = "Комментарий";
    const panel = document.createElement("div");
    panel.className = "rating-comment";
    const textarea = document.createElement("textarea");
    textarea.rows = 2;
    textarea.maxLength = 1000;
    textarea.placeholder = "Дайте комментарий";
    textarea.setAttribute("aria-label", "Комментарий к оценке");
    const submit = document.createElement("button");
    submit.type = "button";
    submit.className = "primary-button";
    submit.textContent = "Отправить";
    const cancel = document.createElement("button");
    cancel.type = "button";
    cancel.className = "secondary-button";
    cancel.textContent = "Отменить";
    const buttons = document.createElement("div");
    buttons.className = "rating-comment-actions";
    buttons.append(submit, cancel);
    panel.append(textarea, buttons);
    actions.append(like, dislike, commentBtn);
    box.append(actions, panel);

    let current = rating?.value || null;
    let savedComment = rating?.comment || "";
    // Окно комментария скрыто по умолчанию; открывается кнопкой «Комментарий».
    let commentOpen = false;
    // Номер последнего запроса оценки: ответ устаревших запросов игнорируется,
    // чтобы быстрый клик «снял → поменял» не рассинхронизировал UI и сервер.
    let lastReq = 0;
    // Число запросов оценки в полёте: пока они идут, «Отправить» комментария
    // блокируется, чтобы не отправить устаревшее значение оценки.
    let ratingInFlight = 0;
    textarea.value = savedComment;

    function paint() {
      like.setAttribute("aria-pressed", current === "like" ? "true" : "false");
      dislike.setAttribute("aria-pressed", current === "dislike" ? "true" : "false");
      commentBtn.hidden = !current;
      panel.hidden = !commentOpen;
    }

    async function send(value, comment) {
      try {
        const response = await fetch(`/api/messages/${message.id}/rating`, {
          method: "PUT",
          headers: {
            "Content-Type": "application/json",
            "X-CSRF-Token": csrfToken(),
          },
          body: JSON.stringify({ value, comment }),
          credentials: "same-origin",
        });
        if (handleUnauthorized(response)) return null;
        if (!response.ok) {
          const error = await readJsonError(response);
          showToast(error.message);
          return null;
        }
        return await response.json();
      } catch (_) {
        showToast("Не удалось сохранить оценку. Проверьте соединение");
        return null;
      }
    }

    async function choose(value) {
      const req = ++lastReq;
      ratingInFlight += 1;
      try {
        if (value === current) {
          // Повторное нажатие той же оценки снимает её вместе с комментарием.
          const data = await send(null, null);
          if (!data || req !== lastReq) return;
          current = null;
          savedComment = "";
          commentOpen = false;
          textarea.value = "";
          paint();
          showToast("Оценка снята", "ok");
          return;
        }
        const data = await send(value, textarea.value);
        if (!data || req !== lastReq) return;
        current = data.value;
        savedComment = data.comment || "";
        paint();
        showToast("Оценка сохранена", "ok");
      } finally {
        ratingInFlight -= 1;
      }
    }

    like.addEventListener("click", () => choose("like"));
    dislike.addEventListener("click", () => choose("dislike"));
    commentBtn.addEventListener("click", () => {
      // Окно открывается с сохранённым комментарием: даже после сбоя
      // «Отправить» или «Отменить» во время полёта запроса поле не
      // показывает устаревший текст.
      textarea.value = savedComment;
      commentOpen = true;
      paint();
      textarea.focus();
    });
    submit.addEventListener("click", async () => {
      // Пока запрос оценки в полёте, отправка не отправляет устаревший
      // `current` — иначе только что поставленная оценка тихо теряется.
      if (ratingInFlight > 0) {
        showToast("Оценка ещё сохраняется — повторите отправку комментария");
        return;
      }
      const req = ++lastReq;
      const data = await send(current, textarea.value);
      if (!data || req !== lastReq) return;
      savedComment = data.comment || "";
      showToast("Комментарий сохранён", "ok");
    });
    cancel.addEventListener("click", () => {
      textarea.value = savedComment;
      commentOpen = false;
      paint();
    });

    paint();
    wrap.append(box);
  }

  function renderStatusNote(wrap, status, previousQuestion) {
    if (status !== "no_reply" && status !== "stopped") return;
    const note = document.createElement("div");
    note.className = "status-note";
    if (status === "stopped") {
      note.textContent = "Ответ остановлен";
    } else {
      note.textContent = "Ответ не получен.";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "link-button";
      retry.textContent = "Повторить";
      retry.addEventListener("click", () => {
        els.question.value = previousQuestion || "";
        autosize();
        els.question.focus();
      });
      note.append(" ", retry);
      note.classList.add("error");
    }
    wrap.append(note);
  }

  function renderMessage(message, previousQuestion, parent = els.messages) {
    const isUser = message.role === "user";
    const wrap = document.createElement("div");
    wrap.className = `msg ${isUser ? "user" : "assistant"}`;
    wrap.dataset.messageId = String(message.id);
    const bubble = document.createElement("div");
    bubble.className = "bubble";
    if (isUser) {
      bubble.textContent = message.content_md || "";
      wrap.append(bubble);
      parent.append(wrap);
      return wrap;
    }
    const content = document.createElement("div");
    content.className = "content";
    if (message.reasoning_md) {
      const reasoning = addReasoningBlock(bubble);
      reasoning.root.hidden = false;
      reasoning.body.textContent = message.reasoning_md;
    }
    if (message.content_html) content.innerHTML = message.content_html;
    else content.textContent = message.content_md || "";
    bubble.append(content);
    if (message.status === "no_answer" && !message.content_md) {
      content.textContent = "Не могу ответить.";
    }
    wrap.append(bubble);
    renderStatusNote(wrap, message.status, previousQuestion);
    if (message.content_md) {
      state.rawByMessage.set(String(message.id), message.content_md);
      addCopyButton(bubble, String(message.id), message.content_md);
      enhanceCitations(content, message.id, message.sources || []);
    }
    renderSources(wrap, message.id, message.sources || []);
    renderRating(wrap, message);
    parent.append(wrap);
    return wrap;
  }

  function clearHistoryControls() {
    state.historyButton?.remove();
    state.historyButton = null;
    state.oldestSeq = null;
    state.historyHasMore = false;
    state.historyLoading = false;
  }

  function updateHistoryButton() {
    if (!state.historyHasMore) {
      state.historyButton?.remove();
      state.historyButton = null;
      return;
    }
    if (state.historyButton) return;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "load-more link-button";
    button.textContent = "Загрузить ещё";
    button.addEventListener("click", loadOlder);
    state.historyButton = button;
    els.messages.prepend(button);
  }

  async function loadOlder() {
    if (!state.chatId || !state.historyHasMore || state.historyLoading) return;
    if (state.oldestSeq == null) return;
    const token = state.loadToken;
    state.historyLoading = true;
    if (state.historyButton) state.historyButton.disabled = true;
    const root = scrollRoot();
    const heightBefore = root.scrollHeight;
    const topBefore = root.scrollTop;
    try {
      const response = await fetch(
        `/api/chats/${state.chatId}/messages?limit=20&before_seq=${state.oldestSeq}`,
        { credentials: "same-origin" },
      );
      if (handleUnauthorized(response)) return;
      if (!response.ok) throw await readJsonError(response);
      const data = await response.json();
      if (token !== state.loadToken) return;
      const fragment = document.createDocumentFragment();
      let previousQuestion = "";
      (data.items || []).forEach((message) => {
        if (message.role === "user") previousQuestion = message.content_md || "";
        renderMessage(message, previousQuestion, fragment);
      });
      const anchor = state.historyButton
        ? state.historyButton.nextSibling
        : els.messages.firstChild;
      els.messages.insertBefore(fragment, anchor);
      root.scrollTop = topBefore + (root.scrollHeight - heightBefore);
      state.oldestSeq = data.oldest_seq;
      state.historyHasMore = Boolean(data.has_more);
      updateHistoryButton();
    } catch (error) {
      if (token !== state.loadToken) return;
      showToast(
        error instanceof HttpError
          ? error.message
          : "Не удалось загрузить историю. Проверьте соединение",
      );
    } finally {
      if (token === state.loadToken) {
        state.historyLoading = false;
        if (state.historyButton) state.historyButton.disabled = false;
      }
    }
  }

  async function openChat(chatId, { keepLimit = false } = {}) {
    if (state.busy) {
      showToast("Дождитесь ответа или остановите генерацию");
      return;
    }
    const token = ++state.loadToken;
    // Вопрос для восстановления в поле ввода: только при повторном открытии
    // активного чата; иначе после 404 подставился бы вопрос из другого чата.
    const reopenQuestion = state.chatId === chatId ? state.currentQuestion : "";
    state.chatId = chatId;
    clearHistoryControls();
    // keepLimit: повторное открытие после chat_limit_reached сохраняет
    // уведомление о потолке (иначе баннер гаснет на время загрузки истории).
    if (!keepLimit) resetLimit();
    renderChats();
    els.messages.replaceChildren();
    const loading = document.createElement("p");
    loading.className = "chat-empty";
    loading.textContent = "Загружаю историю…";
    els.messages.append(loading);
    try {
      const response = await fetch(`/api/chats/${chatId}/messages?limit=2`, {
        credentials: "same-origin",
      });
      if (handleUnauthorized(response)) return;
      if (!response.ok) throw await readJsonError(response);
      const data = await response.json();
      if (token !== state.loadToken) return;
      els.messages.replaceChildren();
      let previousQuestion = "";
      (data.items || []).forEach((message) => {
        if (message.role === "user") previousQuestion = message.content_md || "";
        renderMessage(message, previousQuestion);
      });
      state.oldestSeq = data.oldest_seq;
      state.historyHasMore = Boolean(data.has_more);
      updateHistoryButton();
      const chat = state.chats.find((item) => item.id === chatId);
      els.heading.textContent = chat?.title || "URFU Agent";
      // Сначала закрываем мобильное меню (оно блокирует прокрутку body), затем скроллим.
      closeDrawer();
      followBottom = true;
      scrollToBottom();
    } catch (error) {
      if (token !== state.loadToken) return;
      if (error instanceof HttpError && error.status === 404) {
        leaveDeletedChat(chatId, null, reopenQuestion);
        showToast("Чат удалён", "ok");
        await loadChats();
        return;
      }
      els.messages.replaceChildren();
      const box = document.createElement("p");
      box.className = "chat-error";
      box.textContent = "Не удалось загрузить историю.";
      const retry = document.createElement("button");
      retry.type = "button";
      retry.className = "link-button";
      retry.textContent = "Повторить";
      retry.addEventListener("click", () => openChat(chatId));
      box.append(" ", retry);
      els.messages.append(box);
      if (error instanceof HttpError) showToast(error.message);
    }
  }

  function newChat() {
    if (state.busy) {
      showToast("Дождитесь ответа или остановите генерацию");
      return;
    }
    state.loadToken += 1;
    state.chatId = null;
    state.currentQuestion = "";
    state.currentAssistant = null;
    state.currentSources = [];
    followBottom = true;
    clearHistoryControls();
    resetLimit();
    els.messages.innerHTML = startScreenHtml;
    els.heading.textContent = "URFU Agent";
    renderChats();
    closeDrawer();
    els.question.focus();
  }

  function leaveDeletedChat(chatId, assistant, question) {
    cancelLiveRender();
    if (assistant && assistant.wrap.isConnected) assistant.wrap.remove();
    state.currentAssistant = null;
    state.currentSources = [];
    state.chats = state.chats.filter((item) => item.id !== chatId);
    setBusy(false);
    newChat();
    restoreQuestion(question);
  }

  function focusAfterChatRemoved() {
    const next = els.chatList?.querySelector(".chat-item");
    if (next) next.focus();
    else els.newChat?.focus();
  }

  function deleteModalFocusable() {
    const modal = $(".modal", els.deleteModal);
    if (!modal) return [];
    return Array.from(
      modal.querySelectorAll(
        'button:not([disabled]), [href], input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
      ),
    ).filter((item) => !item.hidden && item.getClientRects().length > 0);
  }

  function requestDeleteChat(chat, trigger) {
    if (state.busy && chat.id === state.chatId) {
      if (trigger && trigger.isConnected) trigger.focus();
      showToast("Дождитесь ответа или остановите генерацию");
      return;
    }
    if (!els.deleteModal) return;
    state.pendingDelete = { id: chat.id, title: chat.title };
    state.deleteReturnFocus = trigger || null;
    if (els.deleteChatName) els.deleteChatName.textContent = chat.title;
    if (els.deleteConfirm) els.deleteConfirm.disabled = false;
    if (els.app) els.app.inert = true;
    els.deleteModal.hidden = false;
    document.body.classList.add("modal-open");
    $(".modal", els.deleteModal)?.focus();
  }

  function closeDeleteModal({ restoreFocus = true } = {}) {
    if (!els.deleteModal || els.deleteModal.hidden) return;
    els.deleteModal.hidden = true;
    if (els.app) els.app.inert = false;
    document.body.classList.remove("modal-open");
    const trigger = state.deleteReturnFocus;
    state.pendingDelete = null;
    state.deleteReturnFocus = null;
    // Возвращаем фокус на живую кнопку «⋯»; если список успел перерисоваться
    // и кнопки уже нет в DOM — на список чатов или кнопку «Новый чат».
    if (restoreFocus) {
      if (trigger && trigger.isConnected) trigger.focus();
      else focusAfterChatRemoved();
    }
  }

  async function confirmDeleteChat() {
    if (state.deleteInFlight || !state.pendingDelete) return;
    const chat = state.pendingDelete;
    if (state.busy && chat.id === state.chatId) {
      closeDeleteModal();
      showToast("Дождитесь ответа или остановите генерацию");
      return;
    }
    const wasActive = state.chatId === chat.id;
    state.deleteInFlight = true;
    if (els.deleteConfirm) els.deleteConfirm.disabled = true;
    try {
      const response = await fetch(`/api/chats/${chat.id}`, {
        method: "DELETE",
        headers: { "X-CSRF-Token": csrfToken() },
        credentials: "same-origin",
      });
      if (handleUnauthorized(response)) return;
      if (response.status === 204) {
        closeDeleteModal({ restoreFocus: false });
        state.chats = state.chats.filter((item) => item.id !== chat.id);
        if (wasActive) {
          newChat();
        } else {
          renderChats();
        }
        showToast("Чат удалён", "ok");
        await loadChats();
        if (!wasActive) focusAfterChatRemoved();
        return;
      }
      const error = await readJsonError(response);
      if (response.status === 404) {
        closeDeleteModal({ restoreFocus: false });
        state.chats = state.chats.filter((item) => item.id !== chat.id);
        if (wasActive) {
          newChat();
        } else {
          renderChats();
        }
        showToast(error.message || "Чат не найден");
        await loadChats();
        if (!wasActive) focusAfterChatRemoved();
        return;
      }
      showToast(error.message || "Не удалось удалить чат");
    } catch (_) {
      showToast("Не удалось удалить чат");
    } finally {
      state.deleteInFlight = false;
      if (els.deleteConfirm) els.deleteConfirm.disabled = false;
      if (
        els.deleteModal &&
        !els.deleteModal.hidden &&
        !els.deleteModal.contains(document.activeElement)
      ) {
        (els.deleteConfirm || $(".modal", els.deleteModal))?.focus();
      }
    }
  }

  function markAssistantStopped(assistant) {
    if (!assistant || assistant.finished || !assistant.wrap.isConnected) return;
    assistant.typing?.remove();
    assistant.wrap.classList.remove("streaming");
    const note = document.createElement("div");
    note.className = "status-note";
    note.textContent = "Ответ остановлен";
    assistant.wrap.append(note);
    assistant.finished = true;
  }

  function finishAssistant(assistant, data) {
    cancelLiveRender();
    assistant.typing?.remove();
    assistant.wrap.classList.remove("streaming");
    assistant.wrap.dataset.messageId = String(data.message_id);
    if (data.content_html) assistant.content.innerHTML = data.content_html;
    if (data.status === "stopped") {
      markAssistantStopped(assistant);
    }
    const raw = cleanCopyText(assistant.rawText || assistant.content.textContent || "");
    state.rawByMessage.set(String(data.message_id), raw);
    if (raw) addCopyButton(assistant.bubble, String(data.message_id), raw);
    enhanceCitations(assistant.content, data.message_id, state.currentSources);
    renderSources(assistant.wrap, data.message_id, state.currentSources);
    renderRating(assistant.wrap, {
      id: data.message_id,
      role: "assistant",
      status: data.status,
      rating: null,
    });
    assistant.finished = true;
    scrollToBottom();
  }

  function restoreQuestion(text) {
    els.question.value = text;
    autosize();
    els.question.focus();
  }

  async function failStream(assistant, text, message) {
    cancelLiveRender();
    if (assistant && assistant.wrap.isConnected) assistant.wrap.remove();
    state.currentAssistant = null;
    restoreQuestion(text);
    if (message) showToast(message);
    if (state.chatId) {
      await openChat(state.chatId);
    }
  }

  async function postMessage(text) {
    const chatIdAtStart = state.chatId;
    state.currentQuestion = text;
    addUserBubble(text);
    const assistant = addAssistantBubble();
    state.currentAssistant = assistant;
    state.currentSources = [];
    state.controller = new AbortController();
    let gotDone = false;
    let metaReceived = false;
    let streamError = null;
    let resolveMeta;
    state.metaWaiter = new Promise((resolve) => {
      resolveMeta = resolve;
    });

    try {
      const response = await fetch("/api/messages", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Accept: "text/event-stream",
          "X-CSRF-Token": csrfToken(),
        },
        body: JSON.stringify({ chat_id: chatIdAtStart, text }),
        credentials: "same-origin",
        signal: state.controller.signal,
      });
      if (handleUnauthorized(response)) {
        throw new HttpError("Требуется вход", 401, "unauthorized");
      }
      if (!response.ok) throw await readJsonError(response);
      if (!response.body) throw new Error("Поток недоступен");

      await readSSE(response, {
        meta(data) {
          metaReceived = true;
          state.chatId = data.chat_id;
          assistant.wrap.dataset.messageId = String(data.message_id);
          els.heading.textContent = data.chat_title || els.heading.textContent;
          resolveMeta();
        },
        delta(data) {
          assistant.rawText += data.text || "";
          queueLiveRender(assistant);
          scrollToBottom();
        },
        reasoning(data) {
          appendReasoning(assistant, data.text || "");
        },
        sources(data) {
          state.currentSources = data.items || [];
        },
        done(data) {
          gotDone = true;
          finishAssistant(assistant, data);
        },
        error(data) {
          streamError = data;
        },
      });

      if (streamError) {
        setBusy(false);
        if (streamError.code === "chat_deleted") {
          const deletedId = state.chatId ?? chatIdAtStart;
          leaveDeletedChat(deletedId, assistant, text);
          showToast("Чат удалён", "ok");
          return;
        }
        await failStream(assistant, text, streamError.message || "Ответ не получен");
      } else if (!gotDone) {
        setBusy(false);
        await failStream(assistant, text, "Соединение с сервером прервалось");
      }
    } catch (error) {
      if (error.name === "AbortError") {
        cancelLiveRender();
        return;
      }
      if (error instanceof HttpError && error.code === "unauthorized") {
        return;
      }
      setBusy(false);
      if (error instanceof HttpError && error.code === "chat_limit_reached") {
        assistant.wrap.remove();
        state.currentAssistant = null;
        setLimitReached();
        showToast(error.message);
        // openChat перерисовывается без сброса потолка (keepLimit): баннер не
        // гаснет на время загрузки истории; newChat синхронно зовёт
        // resetLimit — восстанавливаем состояние после него (п. 33).
        if (chatIdAtStart) await openChat(chatIdAtStart, { keepLimit: true });
        else newChat();
        setLimitReached();
        restoreQuestion(text);
        await loadChats();
        return;
      }
      if (error instanceof HttpError && error.code === "not_found") {
        newChat();
        restoreQuestion(text);
        showToast(error.message);
        return;
      }
      await failStream(
        assistant,
        text,
        error instanceof HttpError ? error.message : "Не удалось получить ответ. Попробуйте ещё раз.",
      );
      if (!metaReceived && !chatIdAtStart) {
        newChat();
        restoreQuestion(text);
      }
    } finally {
      state.metaWaiter = null;
      resolveMeta();
      state.controller = null;
      setBusy(false);
      await loadChats();
    }
  }

  async function stopGeneration() {
    // Флаг от повторного клика: пока идёт await запроса остановки, busy ещё
    // не снят, и второй клик слал бы второй POST /stop и дубль пометки.
    if (!state.busy || state.stopping) return;
    state.stopping = true;
    const assistant = state.currentAssistant;
    const controller = state.controller;
    let chatId = state.chatId;
    try {
      // Стоп до прихода meta: ждём chat_id из первого SSE-события, чтобы
      // отправить серверу POST /stop, а не только оборвать поток.
      if (!chatId && state.metaWaiter && assistant && !assistant.finished) {
        await Promise.race([
          state.metaWaiter,
          new Promise((resolve) => window.setTimeout(resolve, 1000)),
        ]);
        chatId = state.chatId;
      }
      if (!assistant || state.currentAssistant !== assistant || assistant.finished) return;
      if (chatId) {
        let response = null;
        try {
          response = await fetch(`/api/chats/${chatId}/stop`, {
            method: "POST",
            headers: { "X-CSRF-Token": csrfToken() },
            credentials: "same-origin",
          });
        } catch (_) {
          showToast("Не удалось отправить остановку");
        }
        if (response && handleUnauthorized(response)) return;
        if (state.currentAssistant !== assistant || assistant.finished) return;
        if (response && response.status === 404) {
          if (controller && state.controller === controller) controller.abort();
          leaveDeletedChat(chatId, assistant, state.currentQuestion);
          showToast("Чат удалён", "ok");
          await loadChats();
          return;
        }
      }
      // Пока ждали сеть, ответ мог завершиться (done) или начаться новый
      // запрос: не помечаем завершённый ответ и не затираем чужой state.
      if (state.currentAssistant !== assistant || assistant.finished) return;
      markAssistantStopped(assistant);
      state.currentAssistant = null;
      // Абортим только свой стрим: если done пришёл во время await fetch и уже
      // начался новый генерирование, state.controller принадлежит ему.
      if (controller && state.controller === controller) controller.abort();
      setBusy(false);
    } finally {
      state.stopping = false;
    }
    await loadChats();
    if (chatId) {
      // /stop мог вернуть 204, если чат удалили из другой вкладки, пока запрос
      // ждал строку чата: после loadChats его уже нет в списке.
      if (state.chatId === chatId && !state.chats.some((chat) => chat.id === chatId)) {
        leaveDeletedChat(chatId, null, state.currentQuestion);
        showToast("Чат удалён", "ok");
        return;
      }
      window.setTimeout(() => {
        if (state.chatId === chatId) openChat(chatId);
      }, 250);
    }
  }

  function submit(event) {
    event.preventDefault();
    if (state.busy || state.limitReached) return;
    const text = els.question.value.trim();
    if (!text) return;
    els.question.value = "";
    autosize();
    setBusy(true);
    postMessage(text);
  }

  async function readSSE(response, handlers) {
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    const dispatch = (block) => {
      if (!block || block.startsWith(":")) return;
      let event = "message";
      const dataLines = [];
      block.split("\n").forEach((line) => {
        if (line.startsWith("event:")) event = line.slice(6).trim();
        else if (line.startsWith("data:")) dataLines.push(line.slice(5).trimStart());
      });
      if (!dataLines.length) return;
      let payload;
      try {
        payload = JSON.parse(dataLines.join("\n"));
      } catch (_) {
        return;
      }
      const handler = handlers[event];
      if (handler) handler(payload);
    };

    while (true) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, "\n");
      let index;
      while ((index = buffer.indexOf("\n\n")) >= 0) {
        dispatch(buffer.slice(0, index));
        buffer = buffer.slice(index + 2);
      }
    }
    buffer = (buffer + decoder.decode()).replace(/\r\n/g, "\n");
    if (buffer.trim()) dispatch(buffer);
  }

  function bindEvents() {
    els.newChat.addEventListener("click", newChat);
    els.composer.addEventListener("submit", submit);
    els.send.addEventListener("click", () => {
      if (state.busy) stopGeneration();
      else els.composer.requestSubmit();
    });
    els.question.addEventListener("input", autosize);
    els.question.addEventListener("scroll", updateScrollIndicator);
    els.question.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
        event.preventDefault();
        els.composer.requestSubmit();
      }
    });
    els.limitNewChat.addEventListener("click", newChat);
    els.menuToggle?.addEventListener("click", openDrawer);
    els.overlay.addEventListener("click", closeDrawer);
    els.menuCollapse?.addEventListener("click", toggleCollapse);

    els.deleteModal?.querySelectorAll("[data-delete-close]").forEach((button) => {
      button.addEventListener("click", () => {
        if (!state.deleteInFlight) closeDeleteModal();
      });
    });
    els.deleteModal?.addEventListener("click", (event) => {
      if (event.target === els.deleteModal && !state.deleteInFlight) closeDeleteModal();
    });
    els.deleteConfirm?.addEventListener("click", confirmDeleteChat);

    // Клик вне меню чата закрывает его; клик по самой кнопке «⋯» не закрываем,
    // чтобы её обработчик мог переключить меню.
    document.addEventListener(
      "click",
      (event) => {
        if (!chatMenuEl) return;
        if (chatMenuEl.contains(event.target)) return;
        if (chatMenuTrigger && chatMenuTrigger.contains(event.target)) return;
        closeChatMenu({ restoreFocus: chatMenuEl.contains(document.activeElement) });
      },
      true,
    );

    window.addEventListener(
      "scroll",
      () => {
        followBottom = isNearBottom();
        if (scrollRoot().scrollTop < 80) loadOlder();
      },
      { passive: true },
    );

    // При ресайзе окна меняется ширина поля → переносы строк и scrollHeight, поэтому
    // пересчитываем высоту поля и индикатор прокрутки (с дебаунсом).
    let resizeTimer = 0;
    window.addEventListener(
      "resize",
      () => {
        window.clearTimeout(resizeTimer);
        resizeTimer = window.setTimeout(autosize, 120);
      },
      { passive: true },
    );

    // Тултип маркера-точки позиционируется фиксированно: при скролле и
    // ресайзе его позиция устаревает — скрываем.
    window.addEventListener("scroll", hideCitationTooltip, { passive: true });
    window.addEventListener("resize", hideCitationTooltip, { passive: true });

    // Фиксированное меню чата привязано к кнопке «⋯»: прокрутка (в том числе
    // внутри .chat-list, поэтому capture) и ресайз делают позицию устаревшей.
    const dismissChatMenu = () => {
      const restoreFocus = Boolean(chatMenuEl && chatMenuEl.contains(document.activeElement));
      closeChatMenu({ restoreFocus });
    };
    window.addEventListener("scroll", dismissChatMenu, { capture: true, passive: true });
    window.addEventListener("resize", dismissChatMenu, { passive: true });

    els.messages.addEventListener("click", (event) => {
      const example = event.target.closest(".example");
      if (example) {
        els.question.value = example.dataset.question || example.textContent;
        autosize();
        els.question.focus();
        return;
      }
      const citation = event.target.closest(".citation");
      if (!citation) return;
      const item = document.getElementById(
        `source-${citation.dataset.messageId}-${citation.dataset.markerNo}`,
      );
      if (!item) return;
      const group = item.closest("details.source-group");
      if (group) group.open = true;
      item.open = true;
      item.scrollIntoView({ block: "nearest", behavior: "smooth" });
      item.classList.add("highlight");
      window.setTimeout(() => item.classList.remove("highlight"), 1600);
    });

    document.addEventListener("keydown", (event) => {
      if (event.key === "Tab" && els.deleteModal && !els.deleteModal.hidden) {
        const modal = $(".modal", els.deleteModal);
        const focusable = deleteModalFocusable();
        if (!focusable.length) {
          event.preventDefault();
          modal?.focus();
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        const active = document.activeElement;
        if (!els.deleteModal.contains(active) || active === modal) {
          event.preventDefault();
          (event.shiftKey ? last : first).focus();
        } else if (event.shiftKey && active === first) {
          event.preventDefault();
          last.focus();
        } else if (!event.shiftKey && active === last) {
          event.preventDefault();
          first.focus();
        }
        return;
      }
      if (event.key !== "Escape") return;
      if (els.deleteModal && !els.deleteModal.hidden) {
        if (!state.deleteInFlight) closeDeleteModal();
        return;
      }
      if (chatMenuEl) {
        closeChatMenu({ restoreFocus: true });
        return;
      }
      closeDrawer();
    });
  }

  function init() {
    restoreCollapse();
    bindEvents();
    // Бенчлайн высоты одной строки: поле на загрузке пусто, замеряем сразу,
    // до восстановления отложенного вопроса и любых других autosize().
    autosize();
    loadChats();
    try {
      const pending = sessionStorage.getItem("pendingToast");
      if (pending) {
        sessionStorage.removeItem("pendingToast");
        showToast(pending, "ok");
      }
    } catch (_) {}
  }

  init();
})();
