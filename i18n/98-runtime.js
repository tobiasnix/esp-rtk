// SPDX-License-Identifier: AGPL-3.0-only
  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }
  function selectedLanguage() {
    let saved = null;
    try { saved = root.localStorage.getItem(STORAGE_KEY); } catch (_) {}
    if (saved === "de" || saved === "en") return saved;
    return String(root.navigator && root.navigator.language || "en").toLowerCase().indexOf("en") === 0 ? "en" : "de";
  }
  let language = selectedLanguage();
  function translate(key, values) {
    let output = dictionaries[language][key] || dictionaries.en[key] || key;
    Object.keys(values || {}).forEach(function (name) {
      output = output.split("{" + name + "}").join(escapeHtml(values[name]));
    });
    return output;
  }
  function locale() { return language === "de" ? "de-DE" : "en-US"; }
  function formatTime(value) {
    const date = value instanceof Date ? value : new Date(value);
    return date.toLocaleTimeString(locale(), language === "de" ? {hour12:false} : {});
  }
  function formatDate(value) {
    const date = value instanceof Date ? value : new Date(value);
    if (isNaN(date)) return "—";
    const parts = [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(function (n) { return String(n).padStart(2, "0"); });
    return language === "de" ? parts.reverse().join(".") : parts.join("-");
  }
  function formatDateTime(value) {
    const date = value instanceof Date ? value : new Date(value);
    return isNaN(date) ? "—" : formatDate(date) + " " + formatTime(date);
  }
  function apply() {
    if (!root.document) return;
    root.document.documentElement.lang = language;
    root.document.querySelectorAll("[data-i18n]").forEach(function (node) {
      node.textContent = translate(node.getAttribute("data-i18n"));
    });
    root.document.querySelectorAll("[data-i18n-placeholder]").forEach(function (node) {
      node.setAttribute("placeholder", translate(node.getAttribute("data-i18n-placeholder")));
    });
    root.document.querySelectorAll("[data-i18n-value]").forEach(function (node) {
      node.value = translate(node.getAttribute("data-i18n-value"));
    });
    root.document.querySelectorAll("[data-language]").forEach(function (node) {
      node.setAttribute("aria-pressed", String(node.getAttribute("data-language") === language));
    });
  }
  function setLanguage(next) {
    if (next !== "de" && next !== "en") return;
    language = next;
    try { root.localStorage.setItem(STORAGE_KEY, next); } catch (_) {}
    apply();
    if (root.document && root.CustomEvent) root.document.dispatchEvent(new root.CustomEvent("rtk-language-change", {detail:{language:next}}));
  }
  function applyTheme() {
    if (!root.document || !root.document.documentElement) return;
    if (theme === "auto") root.document.documentElement.removeAttribute("data-theme");
    else root.document.documentElement.setAttribute("data-theme", theme);
    root.document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      button.setAttribute("aria-pressed", String(theme === "high-contrast"));
    });
    root.document.querySelectorAll('meta[name="theme-color"]').forEach(function (meta) {
      const dark = /dark/.test(meta.getAttribute("media") || "");
      const colors = THEME_COLORS[theme === "auto" ? (dark ? "dark" : "light") : theme];
      meta.setAttribute("content", colors[meta.getAttribute("data-theme-surface") || "surface"]);
    });
  }
  // Applies a changed theme and announces it; a repeated value changes nothing and stays silent.
  function commitTheme(next, persist) {
    if (next === theme) return;
    theme = next;
    if (persist) { try { root.localStorage.setItem(THEME_KEY, theme); } catch (_) {} }
    applyTheme();
    if (root.document && root.CustomEvent) root.document.dispatchEvent(new root.CustomEvent("rtk-theme-change", {detail:{theme:theme}}));
  }
  function setTheme(name) {
    if (THEMES.indexOf(name) < 0) return false;
    commitTheme(name, true);
    return true;
  }
  function toggleTheme() { setTheme(theme === "high-contrast" ? "auto" : "high-contrast"); }
  function mount() {
    if (!root.document) return;
    root.document.querySelectorAll("[data-language]").forEach(function (button) {
      button.addEventListener("click", function () { setLanguage(button.getAttribute("data-language")); });
    });
    root.document.querySelectorAll("[data-theme-toggle]").forEach(function (button) {
      button.addEventListener("click", toggleTheme);
    });
    applyTheme();
    apply();
  }
