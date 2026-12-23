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

  let lastFocused = null;

  function openModal(id) {
    const modal = document.getElementById(id);
    if (!modal) return;
    lastFocused = document.activeElement;
    modal.hidden = false;
    document.body.classList.add("modal-open");
    $(".modal", modal)?.focus();
  }

  function closeModal(modal) {
    if (!modal || modal.hidden) return;
    modal.hidden = true;
    document.body.classList.remove("modal-open");
    if (lastFocused && lastFocused.isConnected) lastFocused.focus();
  }

  function clearErrors() {
    $$("[data-error-for]").forEach((node) => {
      node.hidden = true;
      node.textContent = "";
    });
  }

  function showFieldErrors(fields) {
    Object.entries(fields || {}).forEach(([field, message]) => {
      const node = document.querySelector(`[data-error-for="${field}"]`);
      if (node) {
        node.textContent = message;
        node.hidden = false;
      }
    });
  }

  async function readError(response) {
    try {
      const data = await response.json();
      return data?.error || {};
    } catch (_) {
      return {};
    }
  }

  async function submitPassword(event) {
    event.preventDefault();
    clearErrors();
    const form = event.currentTarget;
    const button = $("button[type=submit]", form);
    const payload = {
      current_password: form.current_password.value,
      new_password: form.new_password.value,
      new_password_confirm: form.new_password_confirm.value,
    };
    button.disabled = true;
    try {
      const response = await fetch("/api/profile/password", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken(),
        },
        body: JSON.stringify(payload),
        credentials: "same-origin",
      });
      if (handleUnauthorized(response)) return;
      if (response.ok) {
        const data = await response.json();
        const meta = $('meta[name="csrf-token"]');
        if (meta && data.csrf_token) meta.content = data.csrf_token;
        form.reset();
        showToast("Пароль изменён", "ok");
        return;
      }
      const error = await readError(response);
      if (error.details?.fields) {
        showFieldErrors(error.details.fields);
      } else {
        showToast(error.message || "Не удалось изменить пароль");
      }
    } catch (_) {
      showToast("Не удалось изменить пароль");
    } finally {
      button.disabled = false;
    }
  }

  async function deleteHistory() {
    const button = $("#delete-history-confirm");
    button.disabled = true;
    try {
      const response = await fetch("/api/profile/history/delete", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          "X-CSRF-Token": csrfToken(),
        },
        body: JSON.stringify({ confirm: true }),
        credentials: "same-origin",
      });
      if (handleUnauthorized(response)) return;
      if (!response.ok) {
        const error = await readError(response);
        showToast(error.message || "Не удалось удалить историю");
        button.disabled = false;
        return;
      }
      try {
        sessionStorage.setItem("pendingToast", "История чатов удалена");
      } catch (_) {}
      window.location.href = "/";
    } catch (_) {
      showToast("Не удалось удалить историю");
      button.disabled = false;
    }
  }

  function bind() {
    $("#password-form")?.addEventListener("submit", submitPassword);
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
    const confirmBox = $("#delete-confirm");
    const confirmButton = $("#delete-history-confirm");
    confirmBox?.addEventListener("change", () => {
      confirmButton.disabled = !confirmBox.checked;
    });
    confirmButton?.addEventListener("click", deleteHistory);
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape") {
        $$(".modal-backdrop").forEach((backdrop) => closeModal(backdrop));
      }
    });
  }

  bind();
})();
