"""Plugin-Marktplatz im StreamDex OS Adminbereich: Plugins hochladen, veröffentlichen und entfernen.

Hochgeladen wird nur hier. Die StreamDex-App kann veröffentlichte Plugins ansehen und installieren.
Datenmodell in Firebase (Zugriff hier über das Admin-SDK, die Datenbankregeln gelten dafür nicht):
  marketplace/index/<id>  Metadaten, öffentlich lesbar
  marketplace/code/<id>   Quelltext, öffentlich lesbar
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
# In der App fest eingebaute Plugins: Die App installiert keine gleichnamigen Marktplatz-Plugins.
RESERVED_IDS = {"huestudio", "mining", "arena", "tts", "wunschlisten", "turnier", "viewerqueue", "socialrotator",
                "snowball_royale", "bingo", "duck_race", "kill_challenge", "christmas_tree", "ultimate_level_card",
                "marktplatz"}

# Reine Lesehilfe, KEINE Sicherheitsgarantie: Muster, die ein Plugin riskant machen können.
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


def validate_plugin_code(code):
    """Gibt (info, fehler) zurück. info = PLUGIN_INFO als Dict; fehler leer = formal in Ordnung."""
    errors, info = [], {}
    if not isinstance(code, str) or not code.strip():
        return info, ["Die Datei ist leer."]
    if len(code.encode("utf-8")) > MAX_BYTES:
        errors.append("Quelltext ist größer als 200 KB.")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return info, errors + [f"Python-Syntaxfehler: {exc.msg} (Zeile {exc.lineno})."]
    if not any(isinstance(n, ast.FunctionDef) and n.name == "register" for n in tree.body):
        errors.append("Funktion register(api) fehlt.")
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "PLUGIN_INFO" for t in node.targets):
            try:
                info = ast.literal_eval(node.value)
            except ValueError:
                pass
    if not isinstance(info, dict) or not ID_RE.match(str(info.get("id", ""))):
        errors.append("PLUGIN_INFO braucht eine id (a-z, 0-9, _, 3 bis 40 Zeichen).")
    elif info["id"] in RESERVED_IDS:
        errors.append(f"Die ID „{info['id']}“ ist in der App fest eingebaut.")
    return info if isinstance(info, dict) else {}, errors


def publish_plugin(code, author, desc="", actor="Admin"):
    info, errors = validate_plugin_code(code)
    if errors:
        raise ValueError(" ".join(errors))
    pid = str(info["id"])
    meta = {"name": str(info.get("name") or pid)[:60], "author": str(author or "StreamDex").strip()[:40],
            "version": str(info.get("version", "?"))[:20], "desc": str(desc or info.get("description") or "")[:300],
            "sha256": sha256_hex(code), "size": len(code.encode("utf-8")), "time": int(time.time()),
            "published_by": str(actor)[:60], "published_ms": int(time.time() * 1000)}
    db.reference(f"marketplace/code/{pid}").set(code)    # erst Code, dann Index: kein Eintrag ohne Code
    db.reference(f"marketplace/index/{pid}").set(meta)
    write_admin_audit("Plugin veröffentlicht", "Marktplatz", f"{pid} v{meta['version']}", actor)
    return pid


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
    st.caption("Hier lädst du Plugins hoch. In der StreamDex-App können Nutzer sie ansehen und mit einem Klick in den plugins-Ordner installieren.")
    st.warning("Ein Plugin ist Python-Code, der nach der Installation mit vollem Zugriff auf PC und StreamDex läuft, "
               "auch auf die Twitch-Anmeldung. Veröffentliche nur Code, den du selbst gelesen und verstanden hast.")
    published = _dict(db.reference("marketplace/index").get())

    st.markdown("### ⬆️ Plugin hochladen")
    file = st.file_uploader("Plugin-Datei (.py)", type=["py"], key="mp_file")
    c = st.columns(2)
    author = c[0].text_input("Autor", value="StreamDex", key="mp_author", max_chars=40)
    desc = c[1].text_input("Kurzbeschreibung (optional)", key="mp_desc", max_chars=300)
    if file is not None:
        try:
            code = file.getvalue().decode("utf-8")
        except UnicodeDecodeError:
            code = ""
            st.error("Die Datei ist nicht UTF-8-kodiert.")
        if code:
            info, errors = validate_plugin_code(code)
            for err in errors:
                st.error(err)
            if not errors:
                pid = str(info["id"])
                old = _dict(published.get(pid))
                st.info(f"**{info.get('name', pid)}** · ID `{pid}` · v{info.get('version', '?')} · {round(len(code.encode('utf-8')) / 1024, 1)} KB"
                        + (f" · ersetzt veröffentlichte Version v{old.get('version', '?')}" if old else ""))
            findings = risky_findings(code)
            if findings:
                st.warning("Auffällig: " + "; ".join(findings))
            with st.expander("Quelltext ansehen"):
                st.code(code, language="python")
            if st.button("✅ Veröffentlichen", key="mp_publish", type="primary", disabled=bool(errors)):
                try:
                    pid = publish_plugin(code, author, desc, actor)
                    st.success(f"„{pid}“ ist jetzt im Marktplatz.")
                    st.rerun()
                except Exception as exc:
                    st.error(f"Veröffentlichen fehlgeschlagen: {exc}")

    st.divider()
    st.markdown(f"### ✅ Veröffentlicht ({len(published)})")
    if not published:
        st.info("Noch nichts veröffentlicht.")
    for pid, meta in sorted(published.items()):
        meta = _dict(meta)
        with st.container(border=True):
            st.markdown(f"**{meta.get('name', pid)}** · v{meta.get('version', '?')} · von {meta.get('author', '?')}")
            st.caption(f"ID `{pid}` · {round(int(meta.get('size') or 0) / 1024, 1)} KB · {_when(meta.get('published_ms'))}")
            st.write(meta.get("desc") or "—")
            with st.expander("Quelltext ansehen"):
                st.code(db.reference(f"marketplace/code/{pid}").get() or "", language="python")
            if st.button("Aus dem Marktplatz entfernen", key=f"mp_unpub_{pid}"):
                unpublish_plugin(pid, actor)
                st.rerun()
