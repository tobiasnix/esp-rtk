# SPDX-License-Identifier: AGPL-3.0-only
"""Dependency-free web UI backed by the device's local HTTP endpoints.

Protected data is requested exclusively with the HttpOnly session cookie;
secrets never appear in URLs. CSS and JavaScript are served as local assets.
The field app and sign-in share their locally served stylesheet.
"""

from assets import version_html
from cfg_validation import html_escape

APP_V2 = version_html(r"""<!doctype html>
<html lang="en" data-layout="field">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" media="(prefers-color-scheme: light)" data-theme-surface="surface" content="#ffffff">
<meta name="theme-color" media="(prefers-color-scheme: dark)" data-theme-surface="surface" content="#18212c">
<title>RTK Field App</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%23111820'/%3E%3Ctext x='16' y='23' text-anchor='middle' font-family='sans-serif' font-weight='700' font-size='20' fill='white'%3ER%3C/text%3E%3C/svg%3E">
<link rel="preload" href="/fonts/fira-sans-400.woff2?v=ASSET_VERSION" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/app.css?v=ASSET_VERSION">
</head>
<body data-page="app-v2" data-asset-version="ASSET_VERSION">
<div id="app" class="app-shell" aria-busy="true">
  <a class="skip-link" href="#app-main">Skip to content</a>
  <div class="app-workspace">
    <header class="app-header">
      <a id="view-back" class="back-link" href="/#measure" hidden><span aria-hidden="true">‹</span></a>
      <div class="view-heading"><p id="view-kicker" class="kicker" hidden></p><h1 id="view-title">Status</h1><div id="view-title-action" hidden></div></div>
      <div id="header-end" class="header-end" data-slot="header-end">
        <button id="live-state" class="live-state" type="button" aria-label="Open receiver status"><span aria-hidden="true"></span><span><b>Connecting</b><small><span class="pill-word"></span><span class="pill-value"></span><span class="pill-more"></span></small></span></button>
        <div id="header-extra"></div>
      </div>
    </header>
    <section id="shell-connection" class="connection-banner" data-slot="connection" role="status" hidden></section>
    <section id="shell-capacity" class="capacity-banner" data-slot="capacity" hidden></section>
    <p id="i18n-missing" class="notice critical" role="alert" hidden>Language file not loaded – reload the page.</p>
    <p id="rtk-announcer" class="visually-hidden" role="status" aria-live="polite" aria-atomic="true"></p>
    <p id="rtk-feedback-live" class="visually-hidden" aria-live="polite" aria-atomic="true"></p>
    <section id="feedback-dock" class="feedback-dock" data-slot="flow-notices" aria-label="Messages" hidden></section>
    <div id="overlay-root"></div>
    <main id="app-main" tabindex="-1" aria-labelledby="view-title"><div class="initial-loader"><span></span><p>Loading field state …</p></div></main>
    <section id="shell-bottom" class="shell-bottom" hidden>
      <section id="shell-capture" class="capture-strip" data-slot="capture" hidden></section>
      <div id="shell-action-bar" class="shell-action-bar" data-slot="action-bar" hidden></div>
    </section>
    <nav id="mobile-nav" class="mobile-nav" aria-label="Primary navigation"></nav>
  </div>
  <aside class="app-sidebar">
    <a class="app-brand" href="/#measure"><span class="brand-mark" aria-hidden="true">R</span><span><b id="sidebar-name">RTK</b><small>Field App</small></span></a>
    <nav id="desktop-nav" class="primary-nav"></nav>
    <div id="device-summary" class="sidebar-device"><small id="sidebar-version"></small><button id="sign-out" class="sidebar-action" type="button"><span aria-hidden="true">⎋</span><span class="header-action-label">Sign out</span></button></div>
  </aside>
</div>
<p id="shell-lock" class="shell-lock" role="status"></p>
<script defer src="/i18n.js?v=ASSET_VERSION"></script>
<script defer src="/app.js?v=ASSET_VERSION"></script>
</body>
</html>
""")

APP_V2_LOGIN = version_html(r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" media="(prefers-color-scheme: light)" data-theme-surface="surface" content="#ffffff">
<meta name="theme-color" media="(prefers-color-scheme: dark)" data-theme-surface="surface" content="#18212c">
<title data-i18n="login.page_title">Sign in · RTK Field App</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 32 32'%3E%3Crect width='32' height='32' rx='7' fill='%23111820'/%3E%3Ctext x='16' y='23' text-anchor='middle' font-family='sans-serif' font-weight='700' font-size='20' fill='white'%3ER%3C/text%3E%3C/svg%3E">
<link rel="stylesheet" href="/app.css?v=ASSET_VERSION">
</head>
<body data-page="app-v2-login">
<main class="v2-login">
  <form id="v2-login-form" class="login-panel" novalidate>
    <div class="login-heading"><span class="brand-mark" aria-hidden="true">R</span><h1>{display_name}</h1></div>
    <div class="field">
      <label for="v2-device-code" data-i18n="login.code">Device code</label>
      <div class="secret-input">
        <input id="v2-device-code" type="password" required autocomplete="current-password" autocapitalize="off" spellcheck="false" aria-describedby="v2-code-hint">
        <button id="v2-show-code" type="button" aria-pressed="false" data-i18n="login.show">Show</button>
      </div>
      <p id="v2-code-hint" class="muted" data-i18n="login.code_hint">Printed on the receiver label. The code never leaves the device.</p>
    </div>
    <button class="btn primary" type="submit" disabled data-i18n="login.submit">Sign in</button>
    <p id="v2-login-state" class="muted" role="status" aria-live="polite"></p>
    <div class="login-switches" hidden>
      <button type="button" data-language="de" lang="de" aria-pressed="false">Deutsch</button>
      <button type="button" data-language="en" lang="en" aria-pressed="false">English</button>
      <button type="button" data-language="pl" lang="pl" aria-pressed="false">Polski</button>
      <button type="button" data-theme-toggle aria-pressed="false" data-i18n="login.high_contrast">High contrast</button>
    </div>
  </form>
</main>
<script defer src="/i18n.js?v=ASSET_VERSION"></script>
<script defer src="/app.js?v=ASSET_VERSION"></script>
</body>
</html>
""")


def sign_in_page(name):
    return APP_V2_LOGIN.replace("{display_name}", html_escape(name or "RTK"))
