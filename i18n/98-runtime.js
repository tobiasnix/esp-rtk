// SPDX-License-Identifier: AGPL-3.0-only
  function escapeHtml(value) {
    return String(value).replace(/[&<>"']/g, function (c) {
      return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];
    });
  }
  function selectedLanguage() {
    let saved = null;
    try { saved = root.localStorage.getItem(STORAGE_KEY); } catch (_) {}
    if (saved === "de" || saved === "en" || saved === "pl") return saved;
    const preferred = String(root.navigator && root.navigator.language || "en").toLowerCase().split("-")[0];
    return preferred === "en" || preferred === "pl" ? preferred : "de";
  }
  let requestedLanguage = selectedLanguage(), language = requestedLanguage === "pl" ? "en" : requestedLanguage;
  let polishRequest = null, polishLiterals = null;
  function translate(key, values) {
    const catalogue = dictionaries[language] || polishLogin;
    let output = catalogue[key] || dictionaries.en[key] || key;
    Object.keys(values || {}).forEach(function (name) {
      output = output.split("{" + name + "}").join(escapeHtml(values[name]));
    });
    return output;
  }
  function local(value) {
    const entries = language === "de" ? v2de : language === "pl" ? polishLiterals : null;
    return entries && Object.prototype.hasOwnProperty.call(entries, value) ? entries[value] : value;
  }
  const polishForms = {
    point:["punkt", "punkty", "punktów"],
    line:["linia", "linie", "linii"],
    "line point":["punkt linii", "punkty linii", "punktów linii"],
    "object point":["punkt obiektu", "punkty obiektu", "punktów obiektu"],
    satellite:["satelita", "satelity", "satelitów"],
    entry:["wpis", "wpisy", "wpisów"]
  };
  function quantityWord(count, one, many) {
    const n = Number(count);
    if (language === "pl" && Object.prototype.hasOwnProperty.call(polishForms, one)) {
      const few = Number.isInteger(n) && n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 12 || n % 100 > 14);
      return polishForms[one][n === 1 ? 0 : few ? 1 : 2];
    }
    return local(n === 1 ? one : many);
  }
  function locale() { return language === "de" ? "de-DE" : language === "pl" ? "pl-PL" : "en-US"; }
  function formatTime(value) {
    const date = value instanceof Date ? value : new Date(value);
    return date.toLocaleTimeString(locale(), language === "en" ? {} : {hour12:false});
  }
  function formatDate(value) {
    const date = value instanceof Date ? value : new Date(value);
    if (isNaN(date)) return "—";
    const parts = [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(function (n) { return String(n).padStart(2, "0"); });
    return language === "en" ? parts.join("-") : parts.reverse().join(".");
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
  function setLanguageNote(key) {
    if (!root.document) return;
    root.document.querySelectorAll("[data-language-note]").forEach(function (node) {
      node.textContent = key ? translate(key) : "";
      node.hidden = !key;
    });
  }
  function loadPolish() {
    if (!polishRequest) {
      const body = root.document && root.document.body;
      const version = body ? body.getAttribute("data-asset-version") || "" : "";
      polishRequest = Promise.resolve().then(function () {
        return root.fetch("/i18n-pl.json?v=" + encodeURIComponent(version));
      }).then(function (response) {
        if (!response.ok) throw new Error("language download");
        return response.json();
      }).then(function (data) {
        if (!data || !data.messages || typeof data.messages["app.device"] !== "string" || !data.literals) throw new Error("invalid language data");
        dictionaries.pl = Object.assign(Object.create(null), data.messages);
        polishLiterals = Object.assign(Object.create(null), data.literals);
        return true;
      }).catch(function () {
        polishRequest = null;
        return false;
      });
    }
    return polishRequest;
  }
  function commitLanguage(next, persist) {
    language = next;
    if (persist) { try { root.localStorage.setItem(STORAGE_KEY, next); } catch (_) {} }
    apply();
    if (root.document && root.CustomEvent) root.document.dispatchEvent(new root.CustomEvent("rtk-language-change", {detail:{language:next}}));
    return true;
  }
  function setLanguage(next, persist) {
    if (next !== "de" && next !== "en" && next !== "pl") return false;
    const remember = persist !== false;
    requestedLanguage = next;
    setLanguageNote(null);
    const body = root.document && root.document.body;
    if (next !== "pl" || dictionaries.pl || body && body.getAttribute("data-page") === "app-v2-login") {
      return commitLanguage(next, remember);
    }
    return loadPolish().then(function (loaded) {
      if (requestedLanguage !== next) return false;
      if (loaded) return commitLanguage(next, remember);
      setLanguageNote("shell.language_load_failed");
      return false;
    });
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
    if (requestedLanguage === "pl" && language !== "pl") setLanguage("pl", false);
  }
