(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => Array.from(root.querySelectorAll(selector));

  function showToast(message, kind = "error") {
    const container = $("#toast-container");
    if (!container) return;
    const toast = document.createElement("div");
    toast.className = `toast ${kind}`;
    toast.setAttribute("role", "status");
    toast.textContent = message;
    container.append(toast);
    window.setTimeout(() => toast.remove(), 5000);
  }

  let lastFocused = null;

  function openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    lastFocused = document.activeElement;
    modal.hidden = false;
    document.body.classList.add("modal-open");
    const dialog = $(".modal", modal);
    dialog?.focus();
  }

  function closeModal(modal) {
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    document.body.classList.remove("modal-open");
    if (lastFocused && lastFocused.isConnected) lastFocused.focus();
  }

  function setTab(name) {
    $$(".auth-tab").forEach((tab) => {
      const active = tab.dataset.tab === name;
      tab.classList.toggle("active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
    });
    $$(".auth-panel").forEach((panel) => {
      panel.classList.toggle("hidden", panel.id !== `panel-${name}`);
    });
    const first = $(`#panel-${name} input`);
    first?.focus({ preventScroll: true });
  }

  async function copyText(text) {
    try {
      await navigator.clipboard.writeText(text);
      showToast("Адрес скопирован", "ok");
    } catch (_) {
      showToast("Не удалось скопировать адрес");
    }
  }

  function bind() {
    $$("[data-tab]").forEach((tab) => {
      tab.addEventListener("click", () => setTab(tab.dataset.tab));
    });
    $$("[data-open-modal]").forEach((button) => {
      button.addEventListener("click", () => openModal(button.dataset.openModal));
    });
    $$("[data-close-modal]").forEach((button) => {
      button.addEventListener("click", () => closeModal(button.closest(".modal-backdrop")));
    });
    $$(".modal-backdrop").forEach((backdrop) => {
      backdrop.addEventListener("click", (event) => {
        if (event.target === backdrop) closeModal(backdrop);
      });
    });
    $("#copy-support")?.addEventListener("click", () => {
      copyText($("#support-email")?.textContent?.trim() || "");
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        $$(".modal-backdrop").forEach((backdrop) => closeModal(backdrop));
      }
    });
  }

  bind();
})();
