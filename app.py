"""
Balkan Car Rentals — Fleet Console v2.0
Entrypoint: bootstrap DB, auth gate, top nav, route to page.

NOTE: the per-section render modules live in ``views/`` — deliberately NOT
``pages/``. Streamlit treats a directory literally named ``pages`` next to the
entrypoint as a *native multipage app* and auto-builds a sidebar that runs each
file as its own standalone script. Those files only define ``render_<name>(user)``
(no module-level UI), so they render blank. This app navigates via the custom
horizontal top bar (``ui/nav.py``) + the router below, so we keep the section
modules out of the reserved ``pages/`` name to suppress that native menu.
"""
import time

import streamlit as st
import extra_streamlit_components as stx

from config.settings import APP_NAME, APP_TAGLINE, PAGE_ICON, APP_VERSION
from config.i18n import init_lang, t
from config.roles import can
from ui.theme import inject_theme
from core.db import init_db
from ui import auth_view
from ui.nav import top_nav
from views.dashboard    import render_dashboard
from views.reservations import render_reservations
from views.fleet        import render_fleet
from views.customers    import render_customers
from views.finance      import render_finance
from views.settings     import render_settings

st.set_page_config(
    page_title=f"{APP_NAME} · {APP_TAGLINE} v{APP_VERSION}",
    page_icon=PAGE_ICON,
    layout="wide",
    initial_sidebar_state="expanded",   # nav now lives in a collapsible sidebar
)


@st.cache_resource
def _bootstrap():
    init_db()
    return True


_bootstrap()
init_lang()
inject_theme()

# Cookie manager — must be created once per run, before any st.rerun()
cookie_mgr = stx.CookieManager(key="bcr_cm")
cookies = cookie_mgr.get_all() or {}

# Priming reruns: the cookie component only delivers cookies on a later browser
# round-trip. On a fresh load / refresh, give it a few quick reruns to surface the
# remember-me cookie before falling through to the login form — without this, a
# browser refresh signs the user out. We wait for OUR session cookie specifically
# (not merely "any cookie"): the jar can report unrelated cookies a tick before
# the session cookie itself arrives, and the old "not cookies" gate would then
# bail to the login form and drop the session on refresh.
#
# But once the jar has actually been delivered (non-empty) WITHOUT our session
# cookie, the visitor is genuinely logged out — stop priming immediately so the
# login form isn't needlessly stalled for the full budget. The `_tries >= 2`
# guard first gives the jar a couple of round-trips to populate fully (the
# component reports document.cookie atomically, so a present session cookie
# arrives together with the rest), keeping the refresh-restore intact for
# logged-in users. The counter resets on every page reload (fresh session_state).
_COOKIE_RESTORE_TRIES = 8
if "user" not in st.session_state:
    _tries = st.session_state.get("_cookie_tries", 0)
    _logged_out = bool(cookies) and _tries >= 2 and auth_view.COOKIE_NAME not in cookies
    if auth_view.COOKIE_NAME not in cookies and not _logged_out and _tries < _COOKIE_RESTORE_TRIES:
        st.session_state._cookie_tries = _tries + 1
        time.sleep(0.18)
        st.rerun()

# Auth gate
user = auth_view.ensure_authenticated(cookie_mgr, cookies)

# Top nav (returns the selected page key)
page = top_nav(user, cookie_mgr, cookies)

# Defense-in-depth: even if a page key were forced, a visitor can't reach the
# management pages and only admins reach finance. The nav already hides these.
if page in ("reservations", "fleet", "customers") and not can(user, "view_management"):
    page = "dashboard"
if page == "finance" and not can(user, "view_finance"):
    page = "dashboard"

# Router
{
    "dashboard":    render_dashboard,
    "reservations": render_reservations,
    "fleet":        render_fleet,
    "customers":    render_customers,
    "finance":      render_finance,
    "settings":     render_settings,
}.get(page, render_dashboard)(user)
