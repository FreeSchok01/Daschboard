"""Plugin-Marktplatz im StreamDex OS Adminbereich: eingereichte Plugins prüfen, freigeben, ablehnen, entfernen.

Datenmodell in Firebase (Zugriff hier über das Admin-SDK, die Datenbankregeln gelten dafür nicht):
  marketplace/pending/<id>  eingereicht von der App (Metadaten + code)
  marketplace/index/<id>    freigegebene Metadaten, öffentlich lesbar
  marketplace/code/<id>     freigegebener Quelltext, öffentlich lesbar
"""
import ast
import hashlib
import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st
from firebase_admin import db

from admin_audit import write_admin_audit

TZ = ZoneInfo("Europe/Berlin")
ID_RE = re.compile(r"^[a-z0-9_]{3,40}$")
MAX_BYTES = 200_000

# Reine Prüfhilfe für Admins, KEINE Sicherheitsgarantie: Muster, die ein Plugin riskant machen können.
RISKY = [
    (r"\b(subprocess|os\.system|os\.popen|pty)\b", "startet Programme"),
    (r"\b(eval|exec|compile)\s*\(", "führt dynamischen Code aus"),
    (r"\b(socket|ftplib|smtplib|paramiko)\b", "baut eigene Netzwerkverbindungen auf"),
    (r"\b(requests|urllib|httpx|http\.client|webbrowser)\b", "greift auf das Internet zu"),
    (r"\b(base64|zlib|marshal|pickle|codecs)\b", "kodiert oder verschleiert Daten"),
    (r"(twitch_auth|firebase_client|firebase_identity|refresh_token|access_token|oauth)", "erwähnt Zugangsdaten"),
    (r"\b(ctypes|winreg|win32\w*|shutil\.rmtree|os\.remove|os\.unlink)\b", "greift tief ins System ein"),
    (r"\b(getpass|keyring|browser_cookie3|sqlite3)\b", "liest evtl. fremde Daten aus"),
]


def sha256_hex(code):
    return hashlib.sha256(str(code).encode("utf-8")).hexdigest()


def risky_findings(code):
    return [text for pattern, text in RISKY if re.search(pattern, code)]


def validate_pending(pid, entry):
    """Gibt eine Liste von Fehlern zurück; leer = formal in Ordnung."""
    errors = []
    if not ID_RE.match(str(pid)):
        errors.append("Ungültige Plugin-ID.")
    if not isinstance(entry, dict) or not isinstance(entry.get("code"), str):
        return errors + ["Eintrag enthält keinen Quelltext."]
    code = entry["code"]
    if len(code.encode("utf-8")) > MAX_BYTES:
        errors.append("Quelltext ist größer als 200 KB.")
    if sha256_hex(code) != entry.get("sha256"):
        errors.append("Prüfsumme passt nicht zum Quelltext.")
    try:
        tree = ast.parse(code)
        if not any(isinstance(n, ast.FunctionDef) and n.name == "register" for n in tree.body):
            errors.append("Funktion register(api) fehlt.")
    except SyntaxError as exc:
        errors.append(f"Python-Syntaxfehler: {exc.msg} (Zeile {exc.lineno}).")
    return errors


def approve_plugin(pid, entry, actor="Admin"):
    errors = validate_pending(pid, entry)
    if errors:
        raise ValueError(" ".join(errors))
    meta = {k: v for k, v in entry.items() if k != "code"}
    meta.update(approved_by=str(actor)[:60], approved_ms=int(time.time() * 1000))
    db.reference(f"marketplace/code/{pid}").set(entry["code"])    # erst Code, dann Index: kein Eintrag ohne Code
    db.reference(f"marketplace/index/{pid}").set(meta)
    db.reference(f"marketplace/pending/{pid}").delete()
    write_admin_audit("Plugin freigegeben", "Marktplatz", pid, actor)


def reject_plugin(pid, actor="Admin"):
    if ID_RE.match(str(pid)):
        db.reference(f"marketplace/pending/{pid}").delete()
        write_admin_audit("Plugin abgelehnt", "Marktplatz", pid, actor)


def unpublish_plugin(pid, actor="Admin"):
    if ID_RE.match(str(pid)):
        db.reference(f"marketplace/index/{pid}").delete()
        db.reference(f"marketplace/code/{pid}").delete()
        write_admin_audit("Plugin entfernt", "Marktplatz", pid, actor)


def _when(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, TZ).strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return "—"


def _dict(value):
    return value if isinstance(value, dict) else {}


def render_admin_marketplace(actor="Support"):
    st.markdown("## 🛒 Plugin-Marktplatz")
    st.warning(
        "Ein freigegebenes Plugin ist Python-Code, der nach der Installation mit vollem Zugriff auf PC und StreamDex läuft, "
        "auch auf die Twitch-Anmeldung. Gib nur frei, was du im Quelltext gelesen und verstanden hast. "
        "Die Auffälligkeiten unten sind eine Lesehilfe, kein Virenscanner."
    )
    pending = _dict(db.reference("marketplace/pending").get())
    published = _dict(db.reference("marketplace/index").get())
    c = st.columns(2)
    c[0].metric("Zur Prüfung eingereicht", len(pending))
    c[1].metric("Veröffentlicht", len(published))

    tab_pending, tab_live = st.tabs(["📥 Eingereicht", "✅ Veröffentlicht"])
    with tab_pending:
        if not pending:
            st.info("Nichts zu prüfen.")
        for pid, entry in sorted(pending.items(), key=lambda kv: _dict(kv[1]).get("time", 0)):
            entry = _dict(entry)
            with st.container(border=True):
                st.markdown(f"### {entry.get('name', pid)} · v{entry.get('version', '?')}")
                replaces = " · **ersetzt ein veröffentlichtes Plugin**" if pid in published else ""
                st.caption(f"ID `{pid}` · von {entry.get('author', '?')} · {round(int(entry.get('size') or 0) / 1024, 1)} KB · "
                           f"{_when(int(entry.get('time') or 0) * 1000)}{replaces}")
                st.write(entry.get("desc") or "—")
                errors = validate_pending(pid, entry)
                for err in errors:
                    st.error(err)
                code = entry.get("code") if isinstance(entry.get("code"), str) else ""
                findings = risky_findings(code)
                if findings:
                    st.warning("Auffällig: " + "; ".join(findings))
                else:
                    st.success("Keine der bekannten Auffälligkeiten gefunden. Das ersetzt nicht das Lesen des Codes.")
                with st.expander("Quelltext ansehen"):
                    st.code(code, language="python")
                st.caption(f"SHA-256: {sha256_hex(code)}")
                reviewed = st.checkbox("Ich habe den Quelltext gelesen und halte ihn für unbedenklich.", key=f"mp_ok_{pid}")
                b = st.columns(2)
                if b[0].button("✅ Freigeben", key=f"mp_approve_{pid}", disabled=bool(errors) or not reviewed, type="primary"):
                    try:
                        approve_plugin(pid, entry, actor)
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Freigabe fehlgeschlagen: {exc}")
                if b[1].button("🗑️ Ablehnen", key=f"mp_reject_{pid}"):
                    reject_plugin(pid, actor)
                    st.rerun()
    with tab_live:
        if not published:
            st.info("Noch nichts veröffentlicht.")
        for pid, meta in sorted(published.items()):
            meta = _dict(meta)
            with st.container(border=True):
                st.markdown(f"**{meta.get('name', pid)}** · v{meta.get('version', '?')} · von {meta.get('author', '?')}")
                st.caption(f"ID `{pid}` · freigegeben {_when(meta.get('approved_ms'))} von {meta.get('approved_by', '?')}")
                st.write(meta.get("desc") or "—")
                if st.button("Aus dem Marktplatz entfernen", key=f"mp_unpub_{pid}"):
                    unpublish_plugin(pid, actor)
                    st.rerun()
