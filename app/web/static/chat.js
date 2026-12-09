(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const state = {
    chatId: null,
    chats: [],
    busy: false,
    limitReached: false,
    controller: null,
    currentQuestion: "",
    currentAssistant: null,
    currentSources: [],
    rawByMessage: new Map(),
    loadToken: 0,
    oldestSeq: null,
    historyHasMore: false,
    historyLoading: false,
    historyButton: null,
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

  function renderChats() {
    els.chatList.replaceChildren();
    if (!state.chats.length) {
      const empty = document.createElement("p");
      empty.className = "chat-empty";
      empty.textContent = "Пока нет чатов. Начните новый";
      els.chatList.append(empty);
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
        const button = document.createElement("button");
        button.type = "button";
        button.className = `chat-item${chat.id === state.chatId ? " active" : ""}`;
        if (chat.id === state.chatId) button.setAttribute("aria-current", "page");
        button.textContent = chat.title;
        button.dataset.chatId = String(chat.id);
        button.title = chat.title;
        button.addEventListener("click", () => openChat(chat.id));
        els.chatList.append(button);
      });
    });
  }

  function renderChatListError() {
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

  function addAssistantBubble() {
    dismissStartScreen();
    const wrap = document.createElement("div");
    wrap.className = "msg assistant streaming";
    const bubble = document.createElement("div");
    bubble.className = "bubble";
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
    return { wrap, bubble, content, typing, rawText: "" };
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

  function enhanceCitations(wrap, messageId) {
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
      const text = node.nodeValue || "";
      text.replace(/\[(\d{1,2})\]/g, (match, number, offset) => {
        if (offset > last) fragment.append(text.slice(last, offset));
        const button = document.createElement("button");
        button.type = "button";
        button.className = "citation";
        button.textContent = match;
        button.dataset.messageId = String(messageId);
        button.dataset.markerNo = number;
        fragment.append(button);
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
    const panel = document.createElement("div");
    panel.className = "rating-comment";
    const textarea = document.createElement("textarea");
    textarea.rows = 2;
    textarea.maxLength = 1000;
    textarea.placeholder = "Дайте комментарий";
    textarea.setAttribute("aria-label", "Комментарий к оценке");
    const submit = document.createElement("button");
    submit.type = "button";
    submit.className = "link-button";
    submit.textContent = "Отправить";
    panel.append(textarea, submit);
    actions.append(like, dislike);
    box.append(actions, panel);

    let current = rating?.value || null;
    textarea.value = rating?.comment || "";

    function paint() {
      like.setAttribute("aria-pressed", current === "like" ? "true" : "false");
      dislike.setAttribute("aria-pressed", current === "dislike" ? "true" : "false");
      panel.hidden = !current;
    }

    async function send(value, comment) {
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
      return response.json();
    }

    async function choose(value) {
      const data = await send(value, textarea.value);
      if (!data) return;
      current = data.value;
      paint();
      showToast("Оценка сохранена", "ok");
      if (current) textarea.focus();
    }

    like.addEventListener("click", () => choose("like"));
    dislike.addEventListener("click", () => choose("dislike"));
    submit.addEventListener("click", async () => {
      const data = await send(current, textarea.value);
      if (data) showToast("Комментарий сохранён", "ok");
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
      enhanceCitations(content, message.id);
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
      if (error instanceof HttpError) showToast(error.message);
    } finally {
      state.historyLoading = false;
    }
  }

  async function openChat(chatId) {
    if (state.busy) {
      showToast("Дождитесь ответа или остановите генерацию");
      return;
    }
    const token = ++state.loadToken;
    state.chatId = chatId;
    clearHistoryControls();
    resetLimit();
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

  function markAssistantStopped(assistant) {
    if (!assistant) return;
    assistant.typing?.remove();
    assistant.wrap.classList.remove("streaming");
    const note = document.createElement("div");
    note.className = "status-note";
    note.textContent = "Ответ остановлен";
    assistant.wrap.append(note);
  }

  function finishAssistant(assistant, data) {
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
    enhanceCitations(assistant.content, data.message_id);
    renderSources(assistant.wrap, data.message_id, state.currentSources);
    renderRating(assistant.wrap, {
      id: data.message_id,
      role: "assistant",
      status: data.status,
      rating: null,
    });
    scrollToBottom();
  }

  function restoreQuestion(text) {
    els.question.value = text;
    autosize();
    els.question.focus();
  }

  async function failStream(assistant, text, message) {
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
    addUserBubble(text);
    const assistant = addAssistantBubble();
    state.currentAssistant = assistant;
    state.currentSources = [];
    state.controller = new AbortController();
    let gotDone = false;
    let metaReceived = false;
    let streamError = null;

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
        },
        delta(data) {
          assistant.rawText += data.text || "";
          assistant.content.textContent += data.text || "";
          scrollToBottom();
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
        await failStream(assistant, text, streamError.message || "Ответ не получен");
      } else if (!gotDone) {
        setBusy(false);
        await failStream(assistant, text, "Соединение с сервером прервалось");
      }
    } catch (error) {
      if (error.name === "AbortError") {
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
        if (chatIdAtStart) await openChat(chatIdAtStart);
        else newChat();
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
      state.controller = null;
      setBusy(false);
      await loadChats();
    }
  }

  async function stopGeneration() {
    if (!state.busy) return;
    const chatId = state.chatId;
    const assistant = state.currentAssistant;
    if (chatId) {
      try {
        const response = await fetch(`/api/chats/${chatId}/stop`, {
          method: "POST",
          headers: { "X-CSRF-Token": csrfToken() },
          credentials: "same-origin",
        });
        if (handleUnauthorized(response)) return;
      } catch (_) {
        showToast("Не удалось отправить остановку");
      }
    }
    markAssistantStopped(assistant);
    state.currentAssistant = null;
    state.controller?.abort();
    setBusy(false);
    await loadChats();
    if (chatId) {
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
      buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, "\n");
      let index;
      while ((index = buffer.indexOf("\n\n")) >= 0) {
        dispatch(buffer.slice(0, index));
        buffer = buffer.slice(index + 2);
      }
    }
    buffer += decoder.decode();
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
      if (event.key === "Escape") closeDrawer();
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
