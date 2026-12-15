"""TwitchHub Admin-Dashboard & Public Apps (Streamlit Community Cloud)

Links: alle registrierten Streamer (Online/Offline, Version, letzte Aktivität)
Rechts: Live-Support-Chat mit dem ausgewählten Streamer

Firebase-Zugriff per Service-Account (nur hier, nie in der EXE) aus st.secrets.
"""
import hmac
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import firebase_admin
import pandas as pd
import streamlit as st
from firebase_admin import credentials, db

from admin_users import render_user_admin
from admin_overview import render_admin_overview
from admin_audit import render_admin_audit, write_admin_audit
from admin_search import render_admin_search
from admin_events import render_admin_events
from admin_registry import render_admin_registry, render_arcaid_admin
from admin_system import render_admin_system_status
from admin_marketplace import render_admin_marketplace
from device_manager import render_device_manager
from download_manager import render_download_manager
from download_tracking import render_download_redirect
from admin_operations import render_release_center, render_security_center
from beta_apply import admin_beta_applications, render_beta_apply
from feedback_inbox import feedback_panel, new_count
from public_marketplace import render_public_marketplace, render_public_plugin_detail
from creator_profile import render_public_profile
from events import render_public_events, render_public_event
from lurk import lurk_panel
from mod_control_admin import render_mod_control_admin
from shop import (FEATURE_LABELS, GOLD_FEATURES, SILVER_FEATURES, active_features, admin_beta_panel, admin_coupon_panel, admin_free_week_panel, admin_shop_panel, handle_paypal_return, handle_tebex_return, license_tier, migrate_all_legacy_paid_orders, sync_paid_order_entitlements, feature_entitlement_records, render_shop, render_tour_skip)
from stats_panel import stats_panel
from streamer_dashboard import handle_twitch_oauth_callback, has_active_streamer_login, render_streamer_dashboard
from privacy_security import admin_session_is_valid, safe_exception_label
from supporter import admin_supporter_panel, partner_codes_view, supporter_login, team_chat_panel
from theme import apply_theme, header_html
from vacation import start_vacation_bot, vacation_panel
from streamdex_analytics import start_streamdex_analytics_publisher


TZ = ZoneInfo("Europe/Berlin")
ONLINE_STALE_SECONDS = 150      # 60-s-Heartbeat: >2,5 Intervalle ohne Ping = gilt als offline (z.B. Absturz)
LIST_REFRESH_SECONDS = 10
CHAT_REFRESH_SECONDS = 4
ADMIN_NAME = "Support"
SERVER_TS = {".sv": "timestamp"}

# Muss zu GAME_LABELS in app.py passen (gleiche Schlüssel!)
GAMES = {
    "arena": "🚶 2D-Viewer-Arena",
    "mining": "⛏️ Minen",
    "hilo": "🃏 Hi-Lo",
    "slot": "🎰 Slot Machine",
    "megaslot": "🎡 Mega Slot",
    "fishing": "🎣 Angel Game",
    "farming": "🌱 Farm Game",
    "race": "🏎️ Sim Racing",
}
# Streamdex OS: Tools der oberen Leiste (weitere Tools hier ergänzen)
ADMIN_NAV_GROUPS = [
    ("START", [("overview", "🏠 Control Center"), ("apps", "🧩 Produktportfolio"), ("public_products", "🌐 Öffentliche Produktseite")]),
    ("PRODUKTE", [
        ("support", "💬 StreamDex Live-Support"),
        ("devices", "🖥️ Geräteverwaltung"),
        ("downloads", "📥 Download-Verwaltung"),
        ("lurk", "👁️ StreamDex Lurk"),
        ("mod_control", "🛡️ StreamDex Mod Control"),
        ("arcaid", "🗃️ StreamDex Arcaid"),
        ("marketplace", "🛒 Plugin-Marktplatz"),
    ]),
    ("VERWALTUNG", [
        ("users", "👤 Nutzer & Accounts"),
        ("search", "🔎 Globale Suche"),
        ("analytics", "📊 Analytics"),
        ("games", "🎮 Games & Lizenzen"),
        ("shop", "🛒 Shop & Bestellungen"),
        ("coupons", "🎟️ Gutscheine"),
        ("beta", "🧪 Beta-Verwaltung"),
        ("feedback", "🐞 Feedback & Ideen"),
        ("events", "🎉 Event Center"),
        ("bans", "🚫 Sperren"),
    ]),
    ("TEAM", [("supporters", "👥 Supporter"), ("team_chat", "💭 Team-Chat")]),
    ("SYSTEM", [("system", "🩺 System- & Datenstatus"), ("releases", "📦 Release & Versionen"), ("security", "🛡️ Sicherheits-Center"), ("audit", "🧾 Admin-Protokoll")]),
]

ADMIN_PAGE_TITLES = {
    "marketplace": "Plugin-Marktplatz",
    "overview": "Control Center",
    "apps": "Produktportfolio",
    "public_products": "Öffentliche Produktseite",
    "support": "StreamDex Live-Support",
    "devices": "Geräte- und Verbindungsverwaltung",
    "downloads": "Zentrale Download-Verwaltung",
    "lurk": "StreamDex Lurk",
    "mod_control": "StreamDex Mod Control",
    "arcaid": "StreamDex Arcaid",
    "users": "Nutzer & Accounts",
    "search": "Globale Nutzer- & Client-Suche",
    "analytics": "Analytics",
    "games": "Games & Lizenzen",
    "shop": "Shop & Bestellungen",
    "coupons": "Gutscheine",
    "beta": "Beta-Verwaltung",
    "feedback": "Feedback & Ideen",
    "events": "Event Center",
    "bans": "Sperren",
    "supporters": "Supporter",
    "team_chat": "Team-Chat",
    "system": "System- & Datenstatus",
    "releases": "Release & Versions-Center",
    "security": "Sicherheits-Center",
    "audit": "Admin-Aktivitätsprotokoll",
}

OPT_DEFAULT = "➖ wie global"
OPT_ON = "✅ frei"
OPT_OFF = "⛔ gesperrt"


# ----------------------------------------------------------------------------
# Zugang: Passwort-Schutz (Streamlit-Community-Cloud-Apps sind sonst per URL erreichbar)
# ----------------------------------------------------------------------------
ADMIN_SESSION_TTL_S = 4 * 60 * 60
ADMIN_MAX_ATTEMPTS = 5
ADMIN_LOCKOUT_S = 5 * 60


def require_login():
    """Require a time-limited admin session and throttle repeated failures per browser session."""
    now = time.time()
    if st.session_state.get("auth_ok"):
        if admin_session_is_valid(
            st.session_state.get("admin_authenticated_at"), now, ADMIN_SESSION_TTL_S
        ):
            return
        st.session_state.pop("auth_ok", None)
        st.session_state.pop("admin_authenticated_at", None)

    try:
        locked_until = float(st.session_state.get("admin_lockout_until") or 0)
    except (TypeError, ValueError):
        locked_until = 0
    if locked_until > now:
        st.error("Zu viele Fehlversuche. Bitte warte einige Minuten und versuche es erneut.")
        st.stop()
    if locked_until:
        st.session_state.pop("admin_lockout_until", None)
        st.session_state.pop("admin_failed_attempts", None)

    try:
        expected = str(st.secrets["admin"]["password"])
    except Exception:
        st.error("Die Admin-Anmeldung ist nicht konfiguriert. Bitte prüfe die Server-Secrets.")
        st.stop()
    apply_theme()
    st.markdown(header_html("ADMIN LOGIN", "LOCKED"), unsafe_allow_html=True)
    with st.form("login"):
        pw = st.text_input("Passwort", type="password")
        if st.form_submit_button("Anmelden"):
            if hmac.compare_digest(pw.encode("utf-8"), expected.encode("utf-8")):
                st.session_state["auth_ok"] = True
                st.session_state["admin_authenticated_at"] = now
                st.session_state.pop("admin_failed_attempts", None)
                st.session_state.pop("admin_lockout_until", None)
                st.rerun()
            attempts = int(st.session_state.get("admin_failed_attempts") or 0) + 1
            if attempts >= ADMIN_MAX_ATTEMPTS:
                st.session_state["admin_failed_attempts"] = 0
                st.session_state["admin_lockout_until"] = now + ADMIN_LOCKOUT_S
                st.error("Zu viele Fehlversuche. Die Anmeldung ist für fünf Minuten gesperrt.")
            else:
                st.session_state["admin_failed_attempts"] = attempts
                st.error("Falsches Passwort.")
            time.sleep(0.35)
    st.stop()


# ----------------------------------------------------------------------------
# Firebase
# ----------------------------------------------------------------------------
@st.cache_resource(show_spinner=False)
def _connect_firebase():
    try:
        return firebase_admin.get_app()
    except ValueError:
        if "firebase_json" in st.secrets:
            try:
                info = json.loads(st.secrets["firebase_json"])
            except Exception:
                st.error("`firebase_json` in den Secrets ist kein gültiges JSON. Den Dateiinhalt komplett und unverändert einfügen.")
                st.stop()
        else:
            info = dict(st.secrets["firebase"])
        pk = str(info.get("private_key", "")).strip().strip('"').strip("'")
        pk = pk.replace("\\n", "\n").replace("\r\n", "\n")
        info["private_key"] = pk + "\n" if not pk.endswith("\n") else pk
        if not (pk.startswith("-----BEGIN PRIVATE KEY-----") and "-----END PRIVATE KEY-----" in pk):
            st.error("Der `private_key` in den Secrets ist unvollständig oder beschädigt.")
            st.stop()
        try:
            cred = credentials.Certificate(info)
        except ValueError:
            st.error("Der `private_key` konnte nicht gelesen werden.")
            st.stop()
        # Storage-Bucket aus firebase_json oder [firebase] übernehmen;
        # separater Streamlit-Secret-Eintrag hat Vorrang.
        bucket_name = str(
            st.secrets.get("firebase_storage_bucket", "")
            or info.get("storage_bucket", "")
            or info.get("storageBucket", "")
        ).strip().strip('"').strip("'")
        if bucket_name.startswith("gs://"):
            bucket_name = bucket_name[5:].split("/", 1)[0].strip()
        firebase_options = {"databaseURL": st.secrets["firebase_db"]["database_url"]}
        if bucket_name:
            firebase_options["storageBucket"] = bucket_name
        return firebase_admin.initialize_app(cred, firebase_options)


def init_firebase():
    """Verbindet Firebase und stellt sicher, dass der StreamDex Bot (Urlaubsmodus) im Hintergrund läuft."""
    app = _connect_firebase()
    try:
        start_streamdex_analytics_publisher()
    except Exception as e:
        print(f"StreamDex Live-Analytics konnte nicht gestartet werden ({safe_exception_label(e)})")
    try:
        start_vacation_bot(GAMES)
    except Exception as e:
        print(f"StreamDex Bot konnte nicht gestartet werden ({safe_exception_label(e)})")
    return app


def fmt_ago(seconds):
    if seconds is None:
        return "nie"
    seconds = max(0, int(seconds))
    if seconds < 60:
        return f"vor {seconds} s"
    if seconds < 3600:
        return f"vor {seconds // 60} min"
    if seconds < 86400:
        return f"vor {seconds // 3600} h"
    return f"vor {seconds // 86400} d"


def fmt_ts(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, TZ).strftime("%d.%m.%Y %H:%M")
    except Exception:
        return ""


def _p(ns=""):
    return f"{ns}/" if ns else ""


def _presence_rows(ns="", product="StreamDex OS"):
    presence = db.reference(f"{_p(ns)}presence").get() or {}
    meta = db.reference(f"{_p(ns)}chat_meta").get() or {}
    read = db.reference(f"{_p(ns)}admin_state/read").get() or {}
    result = []
    for key, payload in presence.items():
        if not isinstance(payload, dict):
            continue
        # mod_<twitch-id> is a separate product presence, not a second StreamDex OS login.
        if not ns and str(key).startswith("mod_"):
            continue
        tid = str(payload.get("twitch_id") or key)
        if not tid.isdigit():
            continue
        seen = int(payload.get("last_seen") or 0)
        age = (int(time.time() * 1000) - seen) / 1000 if seen else None
        online = payload.get("status") == "online" and age is not None and 0 <= age <= ONLINE_STALE_SECONDS
        m = meta.get(key) if isinstance(meta.get(key), dict) else {}
        last_msg_ts = int(m.get("last_ts") or 0)
        unread = m.get("last_sender") == "streamer" and last_msg_ts > int(read.get(key) or 0)
        result.append({
            "tid": tid, "name": payload.get("twitch_username") or tid,
            "version": payload.get("app_version") or "?",
            "online": online, "age": age, "last_seen": seen,
            "unread": unread, "preview": m.get("last_text", ""),
            "namespace": ns, "presence_key": str(key), "product": product,
            "chat": product in ("StreamDex OS", "StreamDex Lurk"),
            "hw": [h for h in (payload.get("hw_machine"), payload.get("hw_board")) if isinstance(h, str) and len(h) == 64],
            "blocked": payload.get("status") == "blocked",
        })
    return result


def load_streamers(ns=""):
    # Lurk-Unterseiten behalten ihre bisherige, produktbezogene Nutzerliste.
    if ns:
        source_rows = _presence_rows(ns, "StreamDex Lurk")
    else:
        # Ein Twitch-Konto = ein Nutzer. Mehrere Produkt-Presence-Einträge
        # werden anhand der echten Twitch-ID zusammengeführt.
        source_rows = (
            _presence_rows("", "StreamDex OS")
            + _presence_rows("lurk", "StreamDex Lurk")
        )
        core = db.reference("presence").get() or {}
        if isinstance(core, dict):
            mod_rows = []
            for key, payload in core.items():
                if str(key).startswith("mod_") and isinstance(payload, dict):
                    tid = str(payload.get("twitch_id") or str(key)[4:])
                    if tid.isdigit():
                        seen = int(payload.get("last_seen") or 0)
                        age = (int(time.time() * 1000) - seen) / 1000 if seen else None
                        mod_rows.append({
                            "tid": tid, "name": payload.get("twitch_username") or tid,
                            "version": payload.get("app_version") or "?",
                            "online": payload.get("status") == "online" and age is not None and 0 <= age <= ONLINE_STALE_SECONDS,
                            "age": age, "last_seen": seen, "unread": False, "preview": "",
                            "namespace": "", "presence_key": str(key), "product": "StreamDex Mod Control",
                            "chat": False, "hw": [h for h in (payload.get("hw_machine"), payload.get("hw_board")) if isinstance(h, str) and len(h) == 64],
                            "blocked": payload.get("status") == "blocked",
                        })
            source_rows.extend(mod_rows)

    bans_tw = db.reference("bans/twitch").get() or {}
    bans_hw = db.reference("bans/hwid").get() or {}
    grouped = {}
    for app in source_rows:
        tid = app["tid"]
        user = grouped.setdefault(tid, {
            "tid": tid, "name": app["name"], "apps": {}, "hw": [],
            "unread": False, "preview": "", "last_seen": 0, "online": False,
            "banned": tid in bans_tw, "hw_banned": False, "blocked": False,
        })
        if app["name"] and (not user["name"] or user["name"] == tid):
            user["name"] = app["name"]
        user["apps"][app["product"]] = app
        user["hw"].extend(app["hw"])
        user["unread"] = user["unread"] or app["unread"]
        if app["unread"] and app["last_seen"] >= user["last_seen"]:
            user["preview"] = app["preview"]
        user["last_seen"] = max(user["last_seen"], app["last_seen"])
        user["online"] = user["online"] or app["online"]
        user["blocked"] = user["blocked"] or app["blocked"]
    rows = []
    for user in grouped.values():
        user["hw"] = sorted(set(user["hw"]))
        user["hw_banned"] = any(h in bans_hw for h in user["hw"]) and not user["banned"]
        user["version"] = " · ".join(f"{name}: {record['version']}" for name, record in user["apps"].items())
        user["age"] = (int(time.time() * 1000) - user["last_seen"]) / 1000 if user["last_seen"] else None
        rows.append(user)
    rows.sort(key=lambda r: (not r["unread"], not r["online"], -r["last_seen"]))
    return rows


def load_messages(tid, ns=""):
    data = db.reference(f"{_p(ns)}chats/{tid}/messages").order_by_child("ts").limit_to_last(300).get() or {}
    msgs = [dict(v, id=k) for k, v in data.items() if isinstance(v, dict)]
    msgs.sort(key=lambda m: (int(m.get("ts") or 0), m["id"]))
    return msgs


def send_admin_message(tid, text, name=ADMIN_NAME, ns=""):
    text = text.strip()[:2000]
    if not text:
        return
    db.reference(f"{_p(ns)}chats/{tid}/messages").push({"sender": "admin", "name": name, "text": text, "ts": SERVER_TS})
    db.reference(f"{_p(ns)}chat_meta/{tid}").update({"last_ts": SERVER_TS, "last_sender": "admin", "last_text": text[:100]})


def mark_read(tid, up_to_ts, ns=""):
    if up_to_ts:
        db.reference(f"{_p(ns)}admin_state/read/{tid}").set(int(up_to_ts))


# ----------------------------------------------------------------------------
# UI
# ----------------------------------------------------------------------------
@st.fragment(run_every=LIST_REFRESH_SECONDS)
def streamer_list(search, only_online, ns=""):
    sel_key = f"selected_tid_{ns}" if ns else "selected_tid"
    try:
        rows = load_streamers(ns)
    except Exception as e:
        st.error("Die Aktion konnte wegen eines internen Dienstfehlers nicht abgeschlossen werden. Bitte versuche es erneut.")
        return
    online_count = sum(1 for r in rows if r["online"])
    st.caption(f"🟢 {online_count} online · {len(rows)} registriert")
    q = (search or "").strip().lower()
    shown = [r for r in rows if (not q or q in r["name"].lower()) and (r["online"] or not only_online)]
    if not shown:
        st.info("Keine Streamer gefunden.")
    for r in shown:
        icon = "🚫" if r["banned"] else "⚠️" if r["hw_banned"] else "🟢" if r["online"] else "⚪"
        badge = " 🔴" if r["unread"] else ""
        products = ", ".join(f"{product} v{app['version']}" for product, app in r.get("apps", {}).items()) if r.get("apps") else f"{r.get('product', 'StreamDex Lurk')} v{r['version']}"
        label = f"{icon} {r['name']}{badge} · {products} · {fmt_ago(r['age'])}"
        selected = st.session_state.get(sel_key) == r["tid"]
        if st.button(label, key=f"sel_{ns}_{r['tid']}", use_container_width=True, type="primary" if selected else "secondary"):
            st.session_state[sel_key] = r["tid"]
            st.rerun(scope="app")


@st.fragment(run_every=CHAT_REFRESH_SECONDS)
def chat_messages(tid, ns=""):
    try:
        msgs = load_messages(tid, ns)
    except Exception as e:
        st.error("Der Support-Chat konnte nicht geladen werden. Bitte versuche es erneut.")
        return
    box = st.container(height=520, border=True)
    with box:
        if not msgs:
            st.caption("Noch keine Nachrichten.")
        for m in msgs:
            is_bot = m.get("sender") == "bot"        # automatische Antwort des StreamDex Bots (Urlaubsmodus)
            is_admin = m.get("sender") == "admin" or is_bot
            with st.chat_message("assistant" if is_admin else "user"):
                st.caption(f"{'🤖 ' if is_bot else ''}{m.get('name') or ('Support' if is_admin else 'Streamer')} · {fmt_ts(m.get('ts'))}" + (" · automatisch" if is_bot else ""))
                st.write(m.get("text", ""))
    if msgs:
        mark_read(tid, max(int(m.get("ts") or 0) for m in msgs), ns)


def chat_panel(rows_by_tid, sender_name=ADMIN_NAME, allow_actions=True, ns=""):
    tid = st.session_state.get(f"selected_tid_{ns}" if ns else "selected_tid")
    if not tid:
        st.info("⬅️ Wähle links einen Streamer aus, um den Chat zu öffnen.")
        return
    info = rows_by_tid.get(tid, {})
    name = info.get("name", tid)
    st.subheader(f"💬 {name}")
    st.caption(
        f"Twitch-ID `{tid}` · {'🟢 online' if info.get('online') else '⚪ offline'} · "
        f"zuletzt aktiv {fmt_ago(info.get('age'))}"
    )
    apps = info.get("apps", {})
    if apps:
        st.markdown("**Verwendete StreamDex-Produkte**")
        for product, app in apps.items():
            st.write(f"{'🟢' if app['online'] else '⚪'} **{product}** · Version {app['version']} · zuletzt {fmt_ago(app['age'])}")
        chat_apps = {product: app for product, app in apps.items() if app.get("chat")}
        if chat_apps:
            selected_product = st.selectbox(
                "Support-Chat für Produkt",
                list(chat_apps),
                key=f"support_product_{tid}",
            )
            chat_ns = chat_apps[selected_product]["namespace"]
            chat_key = chat_apps[selected_product]["presence_key"]
            messages_area = st.container()
            prompt = st.chat_input(f"Antwort an {name} · {selected_product} ...", key=f"support_prompt_{tid}_{selected_product}")
            if prompt:
                try:
                    send_admin_message(chat_key, prompt, sender_name, chat_ns)
                except Exception:
                    st.error("Die Nachricht konnte nicht gesendet werden. Bitte versuche es erneut.")
            with messages_area:
                chat_messages(chat_key, chat_ns)
        else:
            st.info("Für die verbundenen Produkte ist aktuell kein Support-Chat-Endpunkt vorhanden.")
    else:
        # Produktbezogene Lurk-Ansicht (separater Tab)
        messages_area = st.container()
        prompt = st.chat_input(f"Antwort an {name} ...")
        if prompt:
            try:
                send_admin_message(tid, prompt, sender_name, ns)
            except Exception:
                st.error("Die Nachricht konnte nicht gesendet werden. Bitte versuche es erneut.")
        with messages_area:
            chat_messages(tid, ns)

    if allow_actions:
        with st.expander("🌐 Globaler Hardware Reset – alle Streamer"):
            st.caption(
                "Setzt die Gerätebindung für alle sicher erkannten StreamDex-Installationen zurück. "
                "Es werden ausschließlich die jeweiligen Presence-UIDs gelöscht. "
                "Twitch-Konten, Statistiken, Support-Chats, Käufe und Hardware-Sperren bleiben erhalten. "
                "Die Desktop-Tools müssen danach neu gestartet werden, damit sie sich erneut verbinden."
            )
            bulk_targets = {}
            for bulk_tid, bulk_info in rows_by_tid.items():
                bulk_apps = bulk_info.get("apps", {}) if isinstance(bulk_info, dict) else {}
                for bulk_product, bulk_app in bulk_apps.items():
                    if not isinstance(bulk_app, dict):
                        continue
                    bulk_key = str(bulk_app.get("presence_key") or "")
                    bulk_ns = str(bulk_app.get("namespace") or "")
                    if bulk_ns not in ("", "lurk") or bulk_key not in (str(bulk_tid), f"mod_{bulk_tid}"):
                        continue
                    bulk_path = f"{_p(bulk_ns)}presence/{bulk_key}/uid"
                    bulk_targets[bulk_path] = {
                        "tid": str(bulk_tid),
                        "name": bulk_info.get("name", str(bulk_tid)),
                        "product": str(bulk_product),
                        "namespace": bulk_ns,
                    }
            st.metric("Erkannte Gerätebindungen", len(bulk_targets))
            bulk_confirm = st.checkbox(
                f"Ja, ich möchte alle {len(bulk_targets)} erkannten Gerätebindungen zurücksetzen.",
                key="confirm_global_hardware_reset",
                disabled=not bulk_targets,
            )
            if st.button(
                "⚠️ Hardware Reset für ALLE durchführen",
                type="primary",
                disabled=not bulk_targets or not bulk_confirm,
                key="global_hardware_reset",
            ):
                reset_count = 0
                failed_count = 0
                for bulk_path, target in bulk_targets.items():
                    try:
                        db.reference(bulk_path).delete()
                        reset_count += 1
                    except Exception:
                        failed_count += 1
                try:
                    write_admin_audit(
                        "Globaler Hardware Reset durchgeführt",
                        "Alle StreamDex-Produkte",
                        f"{reset_count} Gerätebindungen zurückgesetzt; {failed_count} fehlgeschlagen.",
                    )
                except Exception:
                    pass
                if failed_count:
                    st.warning(
                        f"{reset_count} Gerätebindungen zurückgesetzt, {failed_count} konnten nicht zurückgesetzt werden."
                    )
                else:
                    st.success(f"Globaler Hardware Reset abgeschlossen: {reset_count} Gerätebindungen zurückgesetzt.")
                st.info("Die betroffenen Desktop-Tools müssen neu gestartet werden, um ihre Verbindung erneut aufzubauen.")

        with st.expander("🛠️ Geräte & Verbindung verwalten"):
            st.caption(
                "Hardware Reset erneuert ausschließlich die Gerätebindung der ausgewählten StreamDex-App. "
                "Twitch-Konto, Support-Nachrichten, Statistiken, Käufe und Hardware-Sperren bleiben erhalten. "
                "Das Tool muss anschließend erneut gestartet und gegebenenfalls mit Twitch angemeldet werden."
            )
            reset_targets = []
            for product, app in apps.items():
                presence_key = str(app.get("presence_key") or "")
                app_ns = str(app.get("namespace") or "")
                if app_ns not in ("", "lurk") or not (presence_key == tid or presence_key == f"mod_{tid}"):
                    continue
                reset_targets.append((product, app_ns, presence_key))
            if not reset_targets and not apps:
                presence_key = tid
                if ns in ("", "lurk"):
                    reset_targets.append((info.get("product") or "StreamDex", ns, presence_key))
            if reset_targets:
                target_labels = {
                    f"{product} · {'Lurk' if app_ns == 'lurk' else 'StreamDex'}": (product, app_ns, presence_key)
                    for product, app_ns, presence_key in reset_targets
                }
                selected_label = st.selectbox(
                    "Gerät / Produkt auswählen",
                    list(target_labels),
                    key=f"hardware_reset_target_{ns}_{tid}",
                )
                selected_product, selected_ns, selected_key = target_labels[selected_label]
                confirm = st.checkbox(
                    f"Ja, Gerätebindung für {selected_product} wirklich erneuern",
                    key=f"confirm_hardware_reset_{selected_ns}_{tid}_{selected_product}",
                )
                if st.button(
                    "🔧 Hardware Reset durchführen",
                    disabled=not confirm,
                    type="primary",
                    key=f"hardware_reset_{selected_ns}_{tid}_{selected_product}",
                ):
                    try:
                        db.reference(f"{_p(selected_ns)}presence/{selected_key}/uid").delete()
                        write_admin_audit(
                            "Hardware Reset durchgeführt",
                            selected_product,
                            f"{name} ({tid}) · Presence {selected_ns or 'StreamDex'}/{selected_key}",
                        )
                        st.success(
                            f"Gerätebindung für {selected_product} zurückgesetzt. "
                            "Das Tool kann jetzt eine neue Verbindung aufbauen."
                        )
                    except Exception:
                        st.error("Hardware Reset fehlgeschlagen. Die Firebase-Verbindung konnte nicht aktualisiert werden.")
            else:
                st.info("Für dieses Konto wurde kein sicher zuordenbarer Geräte-Eintrag gefunden.")


def games_panel(allow_free_week=False):
    st.caption(
        "StreamDex v6 vergibt Rechte ausschließlich über bezahlte Lizenzen. "
        "Globale Freigaben bleiben dauerhaft aus; zeitlich begrenzte Ausnahmen laufen über Free Week."
    )
    try:
        # Nur Admin-Aufrufe dürfen die einmalige Migration / Bereinigung auslösen.
        if allow_free_week:
            migrate_all_legacy_paid_orders()
        g_global = db.reference("game_flags/global").get() or {}
        rows = load_streamers()
        g_global = g_global if isinstance(g_global, dict) else {}
        forced_global = {key: False for key in (set(GAMES) | set(g_global))}
        if allow_free_week and g_global != forced_global:
            db.reference("game_flags/global").set(forced_global)
    except Exception:
        st.error("Die Rechteübersicht konnte wegen eines internen Dienstfehlers nicht geladen werden. Bitte versuche es erneut.")
        return

    st.subheader("🌍 Global")
    st.info(
        "Alle globalen Game-Schalter sind dauerhaft deaktiviert. "
        "Kostenloser Zugriff für alle ist nur während einer ausdrücklich geplanten Free Week möglich."
    )
    global_df = pd.DataFrame([
        {"Game": label, "Globale Freigabe": "⛔ Dauerhaft deaktiviert"}
        for label in GAMES.values()
    ])
    st.dataframe(global_df, hide_index=True, use_container_width=True)
    if allow_free_week:
        admin_free_week_panel()
    else:
        st.caption("Die Free-Week-Steuerung ist nur im Admin-Bereich verfügbar.")

    st.divider()
    st.subheader("👤 Aktive Kaufrechte pro Streamer")
    st.caption(
        "Diese Übersicht zeigt echte Lifetime- und Zeitlizenzen. Beta-Status und alte manuelle Game-Schalter "
        "werden in v6 nicht als Kaufnachweis akzeptiert."
    )
    if not rows:
        st.info("Noch keine Streamer registriert.")
        return
    q = st.text_input("Streamer suchen", key="games_search", placeholder="Twitch-Name ...")
    shown = [row for row in rows if not q.strip() or q.strip().lower() in row["name"].lower()]

    # Admin-Reparatur: bereits bezahlte Bestellungen erneut auf das eindeutig
    # zugeordnete Twitch-Konto übertragen und in beide von der Desktop-App
    # gelesenen Firebase-Pfade spiegeln. Die Aktion bleibt bewusst manuell.
    if allow_free_week and shown:
        repair_labels = ["Konto auswählen …", "Alle angezeigten Konten"] + [
            f"{row['name']} · {row['tid']}" for row in shown
        ]
        repair_choice = st.selectbox(
            "Bezahlte Lizenz einem StreamDex-Konto zuordnen",
            repair_labels,
            key="games_license_repair_target",
        )
        if st.button(
            "🔄 Gekaufte Lizenz übertragen & App-Freigaben synchronisieren",
            type="primary",
            use_container_width=True,
            disabled=repair_choice == "Konto auswählen …",
            key="games_license_repair_run",
        ):
            targets = shown if repair_choice == "Alle angezeigten Konten" else [
                row for row in shown if repair_choice == f"{row['name']} · {row['tid']}"
            ]
            total_matched = total_synced = 0
            repair_errors = []
            for target in targets:
                try:
                    result = sync_paid_order_entitlements(str(target["tid"]))
                    total_matched += int(result.get("matched_orders") or 0)
                    total_synced += int(result.get("synced_orders") or 0)
                    repair_errors.extend(
                        f"{target['name']} ({target['tid']}): {message}"
                        for message in result.get("errors", [])
                    )
                except Exception as exc:
                    repair_errors.append(f"{target['name']} ({target['tid']}): {type(exc).__name__}")
            if total_matched:
                st.success(
                    f"Lizenzübertragung abgeschlossen: {total_synced} von "
                    f"{total_matched} bezahlten Bestellungen synchronisiert. "
                    "Die Desktop-App kann die aktualisierten Rechte beim nächsten Firebase-Abgleich laden."
                )
            else:
                st.warning(
                    "Für die ausgewählten Konten wurde keine bezahlte Bestellung mit passender Twitch-ID gefunden. "
                    "Bitte prüfe im Shop die Zuordnung der Bestellung zur Twitch-ID."
                )
            if repair_errors:
                st.error("Einige Rechte konnten nicht übertragen werden: " + " · ".join(repair_errors[:8]))

    result_rows = []
    now_ms = int(time.time() * 1000)
    for row in shown:
        tid = str(row["tid"])
        # Keep paid entitlements separate from the temporary Free-Weekend overlay.
        paid_rights = set(active_features(tid, include_free_week=False))
        all_rights = set(active_features(tid))
        temporary_rights = all_rights - paid_rights
        records = feature_entitlement_records(tid)

        paid_tier = license_tier(paid_rights)
        package_features = (
            GOLD_FEATURES if paid_tier == "GOLD"
            else SILVER_FEATURES if paid_tier == "SILBER"
            else set()
        )
        if package_features:
            package_records = [
                records.get(feature) for feature in package_features
            ] if isinstance(records, dict) else []
            if package_records and all(
                isinstance(record, dict) and record.get("license_type") == "lifetime"
                for record in package_records
            ):
                duration_label = "Lifetime"
            else:
                expiries = []
                for record in package_records:
                    if not isinstance(record, dict) or record.get("license_type") == "lifetime":
                        continue
                    try:
                        expiry_ms = int(record.get("expires_at_ms") or 0)
                    except (TypeError, ValueError):
                        expiry_ms = 0
                    if expiry_ms > now_ms:
                        expiries.append(expiry_ms)
                if expiries:
                    expiry = datetime.fromtimestamp(min(expiries) / 1000, TZ)
                    duration_label = "bis " + expiry.strftime("%d.%m.%Y")
                else:
                    duration_label = "Laufzeit nicht vollständig erfasst"
            emoji = "🥇" if paid_tier == "GOLD" else "🥈"
            package_label = f"{emoji} StreamDex {paid_tier} · {duration_label}"
        elif paid_rights:
            package_label = "Einzelrechte"
        elif temporary_rights:
            package_label = f"FREE · {len(temporary_rights)} Free-Weekend-Rechte"
        else:
            package_label = "FREE"

        display_rights = {
            feature for feature in (paid_rights | temporary_rights)
            if not feature.startswith("legacy.")
        }
        labels = []
        for feature in sorted(display_rights):
            label = FEATURE_LABELS.get(feature, feature)
            record = records.get(feature) if isinstance(records, dict) else None
            if feature in paid_rights:
                if isinstance(record, dict) and record.get("license_type") == "lifetime":
                    status = "Lifetime"
                else:
                    try:
                        expiry_ms = int(record.get("expires_at_ms") or 0) if isinstance(record, dict) else 0
                    except (TypeError, ValueError):
                        expiry_ms = 0
                    if expiry_ms > now_ms:
                        expiry = datetime.fromtimestamp(expiry_ms / 1000, TZ)
                        status = "bis " + expiry.strftime("%d.%m.%Y")
                    else:
                        status = "Kaufrecht prüfen"
            else:
                status = "Free Weekend"
            labels.append(f"{label} ({status})")
        result_rows.append({
            "Streamer": row["name"],
            "Twitch-ID": tid,
            "Plattform-Lizenz": package_label,
            "Aktive Rechte": " · ".join(labels) if labels else "Keine aktiven Einzelrechte",
        })
    st.dataframe(pd.DataFrame(result_rows), hide_index=True, use_container_width=True)


def ban_streamer(row, reason, with_hw=True):
    reason = (reason or "").strip()[:300] or "Kein Grund angegeben."
    db.reference(f"bans/twitch/{row['tid']}").set({"reason": reason, "name": row["name"], "ts": SERVER_TS})
    if with_hw:
        for h in row["hw"]:
            db.reference(f"bans/hwid/{h}").set({"reason": reason, "tid": row["tid"], "name": row["name"], "ts": SERVER_TS})
    write_admin_audit("Sperre aktiviert", "Sicherheit", f"{row['name']} ({row['tid']})")


def unban_streamer(tid):
    db.reference(f"bans/twitch/{tid}").delete()
    for h, v in (db.reference("bans/hwid").get() or {}).items():
        if isinstance(v, dict) and str(v.get("tid")) == str(tid):
            db.reference(f"bans/hwid/{h}").delete()
    write_admin_audit("Sperre aufgehoben", "Sicherheit", str(tid))


def bans_panel(ns=""):
    try:
        rows = load_streamers(ns)
        bans_tw = db.reference("bans/twitch").get() or {}
        bans_hw = db.reference("bans/hwid").get() or {}
    except Exception as e:
        st.error("Die Aktion konnte wegen eines internen Dienstfehlers nicht abgeschlossen werden. Bitte versuche es erneut.")
        return

    st.subheader("🚫 Streamer ausschließen")
    candidates = [r for r in rows if not r["banned"]]
    if not candidates:
        st.info("Keine Streamer zum Ausschließen vorhanden.")
    else:
        by_label = {f"{r['name']} ({r['tid']})": r for r in candidates}
        choice = st.selectbox("Streamer", list(by_label), key="ban_pick")
        row = by_label[choice]
        reason = st.text_input("Grund (sieht der Streamer)", key="ban_reason", max_chars=300)
        with_hw = st.checkbox("Hardware mitsperren", value=True, key="ban_hw")
        confirm = st.checkbox(f"Ja, {row['name']} wirklich ausschließen", key="ban_confirm")
        if st.button("🚫 Ausschließen", type="primary", disabled=not confirm, key="ban_go"):
            ban_streamer(row, reason, with_hw)
            st.success(f"{row['name']} wurde ausgeschlossen.")
            st.rerun()

    st.subheader("📋 Aktive Sperren")
    if not bans_tw:
        st.info("Keine aktiven Sperren.")
    for tid, b in bans_tw.items():
        b = b if isinstance(b, dict) else {}
        n_hw = sum(1 for v in bans_hw.values() if isinstance(v, dict) and str(v.get("tid")) == str(tid))
        c1, c2 = st.columns([5, 1])
        c1.write(f"🚫 **{b.get('name') or tid}** (`{tid}`) · seit {fmt_ts(b.get('ts'))} · {n_hw} Gerät(e) · Grund: {b.get('reason', '')}")
        if c2.button("Aufheben", key=f"unban_{tid}"):
            unban_streamer(tid)
            st.success("Sperre aufgehoben.")
            st.rerun()


def _fb_label(tool="streamdex"):
    n = new_count(tool)
    return f"🐞 Bugs & Ideen ({n})" if n else "🐞 Bugs & Ideen"


def support_main():
    st.set_page_config(page_title="Streamdex Support", page_icon="🛟", layout="wide")
    init_firebase()
    apply_theme()
    me = supporter_login()
    top_l, top_r = st.columns([6, 1], vertical_alignment="center")
    top_l.markdown(header_html(f"SUPPORT · {me['name']}"), unsafe_allow_html=True)
    if top_r.button("Abmelden"):
        st.session_state.clear()
        st.rerun()

    tab_chat, tab_games, tab_codes, tab_beta, tab_fb, tab_team = st.tabs(
        ["💬 Live-Chat", "🎮 Freigaben", "🎟️ Partner-Codes", "🧪 Beta", _fb_label(), "💭 Team-Chat"]
    )
    with tab_chat:
        left, right = st.columns([1, 2], gap="large")
        with left:
            st.subheader("Streamer")
            search = st.text_input("Suche", placeholder="Twitch-Name ...", label_visibility="collapsed")
            only_online = st.toggle("Nur online", value=False)
            streamer_list(search, only_online)
        with right:
            try:
                rows_by_tid = {r["tid"]: r for r in load_streamers()}
            except Exception:
                rows_by_tid = {}
            chat_panel(rows_by_tid, sender_name=me["name"], allow_actions=False)
    with tab_games:
        games_panel()
    with tab_codes:
        try:
            partner_codes_view()
        except Exception as e:
            st.error("Die Aktion konnte wegen eines internen Dienstfehlers nicht abgeschlossen werden. Bitte versuche es erneut.")
    with tab_beta:
        try:
            t_apps, t_testers = st.tabs(["📝 Bewerbungen", "🧪 Beta-Tester"])
            with t_apps:
                admin_beta_applications(GAMES, me["name"], is_admin=False)
            with t_testers:
                admin_beta_panel(GAMES, load_streamers())
        except Exception as e:
            st.error("Die Aktion konnte wegen eines internen Dienstfehlers nicht abgeschlossen werden. Bitte versuche es erneut.")
    with tab_fb:
        feedback_panel(me["name"], is_admin=False, tool="streamdex")
    with tab_team:
        team_chat_panel(me["name"])


def main():
    # Tebex returns to this page; StreamDex asks Tebex's API for the stored basket before fulfilment.
    if "shop" in st.query_params and "tebex_cancel" in st.query_params:
        st.set_page_config(page_title="StreamDex Shop", page_icon="🛒", layout="wide")
        init_firebase()
        order_code = str(st.query_params.get("order_ref", "") or "").strip().upper()
        username = str(st.query_params.get("u", "") or "")
        if order_code.startswith("SDX-") and len(order_code) == 10:
            pending = db.reference(f"shop/orders/{order_code}").get()
            if (isinstance(pending, dict) and pending.get("status") == "pending"
                    and pending.get("payment_provider") == "tebex"):
                st.session_state["cart_tid"] = str(pending.get("tid") or "")
                st.session_state["order"] = (order_code, str(pending.get("price") or "0.00"))
        st.session_state["flash"] = "Der Tebex-Checkout wurde abgebrochen. Es wurde nichts freigeschaltet."
        st.query_params.clear()
        st.query_params["shop"] = "1"
        if username:
            st.query_params["u"] = username
        st.rerun()
        return

    if "shop" in st.query_params and "tebex_return" in st.query_params and "order_ref" in st.query_params:
        st.set_page_config(page_title="StreamDex Shop", page_icon="🛒", layout="wide")
        init_firebase()
        order_code = str(st.query_params.get("order_ref", "") or "").strip().upper()
        username = str(st.query_params.get("u", "") or "")
        ok, message = handle_tebex_return(order_code)
        st.session_state["flash"] = message
        if order_code.startswith("SDX-") and len(order_code) == 10:
            returned = db.reference(f"shop/orders/{order_code}").get()
            if isinstance(returned, dict) and str(returned.get("tid") or ""):
                st.session_state["cart_tid"] = str(returned.get("tid"))
                if returned.get("status") == "paid":
                    if ok:
                        st.session_state.pop("order", None)
                        st.session_state["download_order_code"] = order_code
                    else:
                        # Zahlung verbucht, Lizenzschreiben fehlgeschlagen: Checkout sichtbar
                        # lassen, damit der Käufer den idempotenten Reparaturlauf starten kann.
                        st.session_state["order"] = (order_code, str(returned.get("price") or "0.00"))
                elif returned.get("status") == "pending":
                    st.session_state["order"] = (order_code, str(returned.get("price") or "0.00"))
                else:
                    st.session_state.pop("order", None)
        st.query_params.clear()
        st.query_params["shop"] = "1"
        if username:
            st.query_params["u"] = username
        st.rerun()
        return

    # PayPal leitet den Käufer nach Freigabe oder Abbruch zurück zum StreamDex-Shop.
    # Capture und Freischaltung laufen serverseitig, bevor normale Seiten gerendert werden.
    if "shop" in st.query_params and "paypal_cancel" in st.query_params:
        st.set_page_config(page_title="StreamDex Shop", page_icon="🛒", layout="wide")
        init_firebase()
        order_code = str(st.query_params.get("order_ref", "") or "").strip().upper()
        username = str(st.query_params.get("u", "") or "")
        if order_code.startswith("SDX-") and len(order_code) == 10:
            pending = db.reference(f"shop/orders/{order_code}").get()
            if (isinstance(pending, dict) and pending.get("status") == "pending"
                    and pending.get("payment_provider") == "paypal"):
                st.session_state["cart_tid"] = str(pending.get("tid") or "")
                st.session_state["order"] = (order_code, str(pending.get("price") or "0.00"))
        st.session_state["flash"] = "Die PayPal-Zahlung wurde abgebrochen. Es wurde nichts freigeschaltet."
        st.query_params.clear()
        st.query_params["shop"] = "1"
        if username:
            st.query_params["u"] = username
        st.rerun()
        return

    if "shop" in st.query_params and "paypal_return" in st.query_params and "token" in st.query_params:
        st.set_page_config(page_title="StreamDex Shop", page_icon="🛒", layout="wide")
        init_firebase()
        paypal_order_id = str(st.query_params.get("token", "") or "")
        payer_id = str(st.query_params.get("PayerID", "") or "")
        order_code = str(st.query_params.get("order_ref", "") or "").strip().upper()
        username = str(st.query_params.get("u", "") or "")
        ok, message = handle_paypal_return(paypal_order_id, payer_id)
        st.session_state["flash"] = message
        if order_code.startswith("SDX-") and len(order_code) == 10:
            returned = db.reference(f"shop/orders/{order_code}").get()
            if isinstance(returned, dict) and str(returned.get("tid") or ""):
                st.session_state["cart_tid"] = str(returned.get("tid"))
                if returned.get("status") == "paid":
                    if ok:
                        st.session_state.pop("order", None)
                        st.session_state["download_order_code"] = order_code
                    else:
                        # Zahlung verbucht, Lizenzschreiben fehlgeschlagen: Checkout sichtbar
                        # lassen, damit der Käufer den idempotenten Reparaturlauf starten kann.
                        st.session_state["order"] = (order_code, str(returned.get("price") or "0.00"))
                elif returned.get("status") == "pending":
                    st.session_state["order"] = (order_code, str(returned.get("price") or "0.00"))
                else:
                    st.session_state.pop("order", None)
        st.query_params.clear()
        st.query_params["shop"] = "1"
        if username:
            st.query_params["u"] = username
        st.rerun()
        return

    # Twitch leitet den Authorization-Code an die App-Startseite zurück.
    # Callback vor allen anderen Routen verarbeiten, damit Code und State nie als Shop-URL landen.
    if "code" in st.query_params or "error" in st.query_params:
        st.set_page_config(page_title="StreamDex Twitch Login", page_icon="🟣", layout="wide")
        # The one-time OAuth state is checked against Firebase before exchanging the code.
        init_firebase()
        if handle_twitch_oauth_callback():
            # Normalize the browser URL after Twitch has returned. The OAuth
            # redirect URI stays at the registered site root; the app then
            # always lands on the explicit dashboard route.
            st.query_params.clear()
            st.query_params["dashboard"] = "1"
            st.rerun()
        return

    if "download_track" in st.query_params:
        st.set_page_config(page_title="StreamDex Download", page_icon="📥", layout="centered")
        init_firebase()
        render_download_redirect(str(st.query_params.get("download_track", "")))
        return

    if "plugins" in st.query_params:
        st.set_page_config(page_title="StreamDex Plugin-Marktplatz", page_icon="🧩", layout="wide")
        init_firebase()
        apply_theme()
        render_public_marketplace()
        return

    if "plugin" in st.query_params:
        st.set_page_config(page_title="StreamDex Plugin", page_icon="🧩", layout="wide")
        init_firebase()
        apply_theme()
        render_public_plugin_detail(str(st.query_params.get("plugin", "")))
        return

    if "profile" in st.query_params and str(st.query_params.get("profile", "")) != "1":
        # Öffentliche Creator-Seite: nur ausdrücklich veröffentlichte Profile anzeigen.
        st.set_page_config(page_title="StreamDex Creator-Profil", page_icon="♙", layout="wide")
        init_firebase()
        apply_theme()
        render_public_profile(str(st.query_params.get("profile", "")))
        return

    if "support" in st.query_params:           # Supporter: /?support=1
        support_main()
        return
    if "events" in st.query_params:             # Öffentlich: Eventübersicht /?events=1
        st.set_page_config(page_title="StreamDex Events", page_icon="🎉", layout="wide")
        init_firebase()
        apply_theme()
        render_public_events()
        return
    if "event" in st.query_params:               # Öffentlich: Eventseite /?event=<id>
        st.set_page_config(page_title="StreamDex Event", page_icon="🎉", layout="wide")
        init_firebase()
        apply_theme()
        render_public_event(str(st.query_params.get("event", "")))
        return
    if "beta" in st.query_params:              # Beta-Bewerbung nur nach Login
        st.set_page_config(page_title="StreamDex", page_icon="🧪", layout="wide")
        active_login = has_active_streamer_login()
        if not active_login:
            had_session = bool(st.session_state.get("authenticated_tid"))
            for key in (
                "authenticated_tid", "authenticated_at", "auth_method", "twitch_profile",
                "twitch_oauth_tid", "twitch_oauth_access_token", "twitch_oauth_refresh_token",
                "twitch_oauth_expires_at", "twitch_oauth_scopes",
                "acct_data", "dashboard_reauth_required",
            ):
                st.session_state.pop(key, None)
            if had_session:
                st.session_state["session_expired"] = True
        init_firebase()
        apply_theme()
        if active_login:
            render_beta_apply()
        else:
            # Ein direkter Aufruf von /?beta=1 zeigt nur die Login-Seite,
            # nicht das Bewerbungsformular oder Download-Links.
            render_streamer_dashboard(GAMES)
        return
    if "skip" in st.query_params:              # Öffentlich: Rundgang überspringen /?skip=1
        st.set_page_config(page_title="Streamdex Rundgang überspringen", page_icon="⏭")
        init_firebase()
        apply_theme()
        render_tour_skip()
        return
    # Öffentlicher Shop nur bei ausdrücklichem Aufruf oder für Shop-Kauf-/Freischaltlinks.
    # Die normale Startseite soll die Streamer-Funktion zeigen, nicht den Shop.
    if "shop" in st.query_params or "u" in st.query_params or "gift" in st.query_params:
        st.set_page_config(page_title="Streamdex Shop", page_icon="🛒")
        init_firebase()
        apply_theme()
        render_shop(GAMES)
        return

    # Standard-Startseite und /?dashboard=1: Streamer-Dashboard mit direktem Twitch-OAuth.
    # Der Callback wird oben verarbeitet; danach landen erfolgreiche Logins hier.
    if ("dashboard" in st.query_params
            or "streamer" in st.query_params
            or "admin" not in st.query_params):
        st.set_page_config(page_title="Streamdex Dashboard", page_icon="📊", layout="wide")
        init_firebase()
        apply_theme()
        render_streamer_dashboard(GAMES)
        return

    st.set_page_config(page_title="TwitchHub Admin", page_icon="🛟", layout="wide")
    require_login()
    init_firebase()
    apply_theme()

    page = st.session_state.get("admin_page", "overview")
    with st.sidebar:
        st.markdown("## ⚡ STREAMDEX OS")
        st.caption("ADMIN CONTROL CENTER")
        st.divider()
        for group_name, group_items in ADMIN_NAV_GROUPS:
            st.markdown(f"**{group_name}**")
            for page_key, page_label in group_items:
                if st.button(
                    page_label,
                    key=f"admin_nav_{page_key}",
                    use_container_width=True,
                    type="primary" if page == page_key else "secondary",
                ):
                    st.session_state["admin_page"] = page_key
                    st.rerun()
            st.markdown("")
        st.divider()
        st.caption("Geschützte Administrator-Sitzung")

    page = st.session_state.get("admin_page", "overview")
    title = ADMIN_PAGE_TITLES.get(page, "Control Center")
    top_l, top_r = st.columns([6, 1], vertical_alignment="center")
    top_l.markdown(header_html(f"ADMIN · {title.upper()}"), unsafe_allow_html=True)
    if top_r.button("Abmelden"):
        st.session_state.clear()
        st.rerun()

    if page == "overview":
        render_admin_overview()
        return
    if page == "apps":
        render_admin_registry()
        return
    if page == "public_products":
        from public_products import render_admin_product_editor
        render_admin_product_editor()
        return
    if page == "arcaid":
        render_arcaid_admin()
        return
    if page == "marketplace":
        render_admin_marketplace(ADMIN_NAME)
        return
    if page == "system":
        render_admin_system_status()
        return
    if page == "releases":
        render_release_center()
        return
    if page == "security":
        render_security_center()
        return
    if page == "audit":
        render_admin_audit()
        return
    if page == "events":
        render_admin_events()
        return
    if page == "mod_control":
        render_mod_control_admin()
        return
    if page == "lurk":
        lurk_panel(
            load_streamers=load_streamers,
            streamer_list=streamer_list,
            chat_panel=chat_panel,
            bans_panel=bans_panel,
            fb_label=lambda: _fb_label("lurk"),
            me=ADMIN_NAME,
        )
        return

    if page == "devices":
        render_device_manager()
        return
    if page == "downloads":
        render_download_manager()
        return
    if page == "support":
        try:
            vacation_panel(ADMIN_NAME)
        except Exception:
            st.error("Der Urlaubsmodus ist gerade nicht verfügbar. Bitte versuche es erneut.")
        left, right = st.columns([1, 2], gap="large")
        with left:
            st.subheader("Streamer")
            search = st.text_input("Suche", placeholder="Twitch-Name ...", label_visibility="collapsed")
            only_online = st.toggle("Nur online", value=False)
            streamer_list(search, only_online)
        with right:
            try:
                rows_by_tid = {r["tid"]: r for r in load_streamers()}
            except Exception:
                rows_by_tid = {}
            chat_panel(rows_by_tid)
        return

    if page == "search":
        render_admin_search()
        return
    if page == "users":
        try:
            render_user_admin()
        except Exception as exc:
            st.error(f"User-Übersicht konnte nicht geladen werden: {type(exc).__name__}")
        return
    if page == "analytics":
        try:
            stats_panel(load_streamers(), GAMES)
        except Exception:
            st.error("Die Statistiken konnten nicht geladen werden. Bitte Firebase-Verbindung prüfen.")
        return
    if page == "games":
        games_panel(allow_free_week=True)
        return
    if page == "shop":
        admin_shop_panel(GAMES)
        return
    if page == "coupons":
        admin_coupon_panel()
        return
    if page == "beta":
        try:
            t_apps, t_testers = st.tabs(["📝 Bewerbungen", "🧪 Beta-Tester"])
            with t_apps:
                admin_beta_applications(GAMES, ADMIN_NAME, is_admin=True)
            with t_testers:
                admin_beta_panel(GAMES, load_streamers())
        except Exception:
            st.error("Die Beta-Verwaltung konnte nicht geladen werden. Bitte Firebase-Verbindung prüfen.")
        return
    if page == "feedback":
        feedback_panel(ADMIN_NAME, is_admin=True, tool="streamdex")
        return
    if page == "bans":
        bans_panel()
        return
    if page == "supporters":
        try:
            admin_supporter_panel()
        except Exception:
            st.error("Die Supporter-Verwaltung konnte nicht geladen werden. Bitte Firebase-Verbindung prüfen.")
        return
    if page == "team_chat":
        team_chat_panel(ADMIN_NAME)
        return

    render_admin_overview()


main()
