(() => {
  "use strict";

  const STORAGE_KEY = "theme";
  const root = document.documentElement;

  function storedTheme() {
    try {
      const value = localStorage.getItem(STORAGE_KEY);
      return value === "dark" || value === "light" ? value : null;
    } catch (_) {
      return null;
    }
  }

  function systemTheme() {
    return window.matchMedia?.("(prefers-color-scheme: dark)")?.matches ? "dark" : "light";
  }

  // Тема применяется до первой отрисовки, чтобы не было вспышки неверной темы.
  // Явный выбор пользователя важнее системной настройки.
  root.dataset.theme = storedTheme() || systemTheme();

  function apply(theme) {
    root.dataset.theme = theme;
    try {
      localStorage.setItem(STORAGE_KEY, theme);
    } catch (_) {}
  }

  function syncToggle(button) {
    // Метка описывает действие кнопки и совпадает с показанной иконкой.
    const label = root.dataset.theme === "dark" ? "Светлая тема" : "Тёмная тема";
    button.setAttribute("aria-label", label);
    button.title = label;
  }

  function bindToggle() {
    const button = document.getElementById("theme-toggle");
    if (!button) return;
    syncToggle(button);
    button.addEventListener("click", () => {
      apply(root.dataset.theme === "dark" ? "light" : "dark");
      syncToggle(button);
    });
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", bindToggle);
  } else {
    bindToggle();
  }
})();
