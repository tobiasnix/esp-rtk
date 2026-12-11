// SPDX-License-Identifier: AGPL-3.0-only
  const api = {dictionaries:dictionaries, v2de:v2de, t:translate, local:local, locale:locale, quantityWord:quantityWord,
               apply:apply, setLanguage:setLanguage,
               applyTheme:applyTheme, toggleTheme:toggleTheme, setTheme:setTheme, themes:THEMES,
               formatTime:formatTime, formatDate:formatDate, formatDateTime:formatDateTime,
               getLanguage:function(){return language;}, getTheme:function(){return theme;},
               escapeHtml:escapeHtml, mount:mount};
  root.RtkI18n = api;
  applyTheme();
  // Another tab changed the choice: follow it without writing it back.
  if (root.addEventListener) root.addEventListener("storage", function (event) {
    if (event.key === THEME_KEY || event.key === null) commitTheme(normalTheme(event.newValue), false);
  });
  if (root.document) {
    if (root.document.readyState === "loading") root.document.addEventListener("DOMContentLoaded", mount);
    else mount();
  }
  if (typeof module !== "undefined" && module.exports) module.exports = api;
