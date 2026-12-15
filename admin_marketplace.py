"""Admin-Verwaltung für den StreamDex Plugin-Marktplatz.

Kompatible Client-Daten bleiben unter marketplace/index/<id> und marketplace/code/<id>.
Vorige Versionen werden zusätzlich unter marketplace/releases/<id>/<key> archiviert.
Bilder liegen in Firebase Storage; in der Datenbank bleiben nur öffentliche Download-URLs.
"""
import ast
import hashlib
import io
import json
import re
import zipfile
import time
import uuid
from datetime import datetime
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

import streamlit as st
from firebase_admin import db, storage

from admin_audit import write_admin_audit

TZ = ZoneInfo("Europe/Berlin")
ID_RE = re.compile(r"^[a-z0-9_]{3,40}$")
MAX_BYTES = 200_000
MAX_SDXP_BYTES = 10 * 1024 * 1024
MAX_MANIFEST_BYTES = 64 * 1024
MAX_IMAGE_BYTES = 5 * 1024 * 1024
MAX_SCREENSHOTS = 6
RESERVED_IDS = {
    "huestudio", "mining", "arena", "tts", "wunschlisten", "turnier",
    "viewerqueue", "socialrotator", "snowball_royale", "bingo", "duck_race",
    "kill_challenge", "christmas_tree", "ultimate_level_card", "marktplatz",
}
CATEGORIES = [
    "Overlay", "Giveaway", "Moderation", "Regie & OBS", "Community",
    "Analyse", "Automatisierung", "Sonstiges",
]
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


def _dict(value):
    return value if isinstance(value, dict) else {}


def _text_list(value):
    parts = value if isinstance(value, (list, tuple)) else str(value or "").splitlines()
    result = []
    for item in parts:
        item = str(item or "").strip()
        if item and item not in result:
            result.append(item[:120])
    return result[:30]


def _safe_image_url(value):
    value = str(value or "").strip()
    parsed = urlparse(value)
    return value if parsed.scheme == "https" and parsed.netloc else ""


def sha256_hex(code):
    return hashlib.sha256(str(code).encode("utf-8")).hexdigest()


def risky_findings(code):
    return [label for pattern, label in RISKY if re.search(pattern, code)]


def validate_plugin_code(code):
    """Gibt PLUGIN_INFO und eine Fehlerliste zurück."""
    errors, info = [], {}
    if not isinstance(code, str) or not code.strip():
        return info, ["Die Datei ist leer."]
    if len(code.encode("utf-8")) > MAX_BYTES:
        errors.append("Quelltext ist größer als 200 KB.")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return info, errors + [f"Python-Syntaxfehler: {exc.msg} (Zeile {exc.lineno})."]
    if not any(isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "register"
               for node in tree.body):
        errors.append("Funktion register(api) fehlt.")
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == "PLUGIN_INFO" for target in node.targets
        ):
            try:
                info = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                pass
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.target.id == "PLUGIN_INFO":
            try:
                info = ast.literal_eval(node.value)
            except (ValueError, TypeError):
                pass
    if not isinstance(info, dict) or not ID_RE.fullmatch(str(info.get("id", ""))):
        errors.append("PLUGIN_INFO braucht eine id (a-z, 0-9, _, 3 bis 40 Zeichen).")
    elif info["id"] in RESERVED_IDS:
        errors.append(f"Die ID {info['id']} ist in der App fest eingebaut.")
    return info if isinstance(info, dict) else {}, errors


def read_sdxp_package(upload):
    """Liest ein SDXP-v1-Paket (ZIP mit manifest.json und plugin.py) sicher ein."""
    if upload is None:
        raise ValueError("Keine SDXP-Datei ausgewählt.")
    raw = upload.getvalue()
    if not raw or len(raw) > MAX_SDXP_BYTES:
        raise ValueError("Eine SDXP-Datei darf maximal 10 MB groß sein.")
    try:
        archive = zipfile.ZipFile(io.BytesIO(raw), "r")
    except (zipfile.BadZipFile, OSError) as exc:
        raise ValueError("Die Datei ist kein gültiges SDXP-Paket. SDXP v1 verwendet ein ZIP-Archiv.") from exc

    with archive:
        members = archive.infolist()
        names = [item.filename for item in members]
        if len(members) != 2 or set(names) != {"manifest.json", "plugin.py"}:
            raise ValueError("SDXP v1 muss genau manifest.json und plugin.py im Hauptverzeichnis enthalten.")
        for item in members:
            if item.is_dir() or item.flag_bits & 0x1:
                raise ValueError("Ordner und verschlüsselte Dateien sind in SDXP v1 nicht erlaubt.")
            if item.filename.startswith(("/", "\\")) or ".." in item.filename.split("/"):
                raise ValueError("Das Paket enthält einen ungültigen Dateipfad.")
            mode = (item.external_attr >> 16) & 0o170000
            if mode == 0o120000:
                raise ValueError("Symbolische Links sind in SDXP-Paketen nicht erlaubt.")
            limit = MAX_MANIFEST_BYTES if item.filename == "manifest.json" else MAX_BYTES
            if item.file_size < 1 or item.file_size > limit:
                raise ValueError(f"{item.filename} ist leer oder überschreitet das erlaubte Größenlimit.")
            if item.compress_size and item.file_size / item.compress_size > 200:
                raise ValueError("Das Paket enthält eine unzulässig stark komprimierte Datei.")
        try:
            manifest = json.loads(archive.read("manifest.json").decode("utf-8"))
            code = archive.read("plugin.py").decode("utf-8")
        except (UnicodeDecodeError, json.JSONDecodeError, KeyError) as exc:
            raise ValueError("manifest.json oder plugin.py ist nicht lesbar (UTF-8 erforderlich).") from exc

    if not isinstance(manifest, dict):
        raise ValueError("manifest.json muss ein JSON-Objekt enthalten.")
    if str(manifest.get("format", "")).lower() != "sdxp":
        raise ValueError("Das Manifest muss format: sdxp enthalten.")
    if manifest.get("format_version") != 1:
        raise ValueError("Diese SDXP-Datei verwendet eine nicht unterstützte Paketversion. Unterstützt wird SDXP v1.")
    if manifest.get("entrypoint") != "plugin.py":
        raise ValueError("Der SDXP-Einstiegspunkt muss plugin.py sein.")

    info, errors = validate_plugin_code(code)
    if errors:
        raise ValueError("Plugin-Code ungültig: " + " ".join(errors))
    manifest_id = str(manifest.get("id") or "")
    manifest_version = str(manifest.get("version") or "")
    if manifest_id != str(info.get("id") or ""):
        raise ValueError("Die Plugin-ID im Manifest stimmt nicht mit PLUGIN_INFO im plugin.py überein.")
    if manifest_version != str(info.get("version") or ""):
        raise ValueError("Die Version im Manifest stimmt nicht mit PLUGIN_INFO im plugin.py überein.")
    return code, info, manifest


def build_sdxp_template():
    """Erstellt ein kleines, direkt bearbeitbares SDXP-v1-Beispielpaket."""
    manifest = {
        "format": "sdxp",
        "format_version": 1,
        "id": "mein_plugin",
        "name": "Mein StreamDex Plugin",
        "version": "1.0.0",
        "author": "Dein Name",
        "description": "Kurze Beschreibung deines Plugins.",
        "category": "Sonstiges",
        "long_description": "Beschreibe hier ausführlich, was dein Plugin macht.",
        "features": ["Erste Funktion", "Zweite Funktion"],
        "compatibility": "StreamDex",
        "requirements": "",
        "entrypoint": "plugin.py",
    }
    code = (
        "PLUGIN_INFO = {\n"
        "    'id': 'mein_plugin',\n"
        "    'name': 'Mein StreamDex Plugin',\n"
        "    'version': '1.0.0',\n"
        "    'description': 'Kurze Beschreibung deines Plugins.'\n"
        "}\n\n"
        "def register(api):\n"
        "    # Hier dein Plugin bei StreamDex registrieren.\n"
        "    return None\n"
    )
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2))
        archive.writestr("plugin.py", code)
    return output.getvalue()


def _storage_bucket_name():
    """Liest den Bucket aus Streamlit Secrets; alte Deployments funktionieren weiter."""
    try:
        value = st.secrets.get("firebase_storage_bucket", "")
        if not value:
            firebase_cfg = st.secrets.get("firebase", {})
            if hasattr(firebase_cfg, "get"):
                value = firebase_cfg.get("storage_bucket", "")
        return str(value or "").strip()
    except Exception:
        return ""


def upload_plugin_image(upload, plugin_id, kind="image"):
    """Optimiert ein Bild und lädt es mit Firebase-Download-Token in Storage hoch."""
    if not upload:
        return ""
    if not ID_RE.fullmatch(str(plugin_id)):
        raise ValueError("Ungültige Plugin-ID.")
    raw = upload.getvalue()
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Ein Bild darf maximal 5 MB groß sein.")
    if str(getattr(upload, "type", "")).lower() not in ("image/jpeg", "image/png", "image/webp"):
        raise ValueError("Erlaubt sind JPG-, PNG- und WEBP-Bilder.")
    bucket_name = _storage_bucket_name()
    if not bucket_name:
        raise RuntimeError(
            "Firebase Storage ist noch nicht konfiguriert. Ergänze in Streamlit Secrets "
            "firebase_storage_bucket = dein-projekt.firebasestorage.app."
        )
    try:
        from PIL import Image, ImageOps
        image = Image.open(io.BytesIO(raw))
        image = ImageOps.exif_transpose(image)
        if image.mode in ("RGBA", "LA"):
            background = Image.new("RGB", image.size, (16, 20, 35))
            background.paste(image.convert("RGB"), mask=image.getchannel("A"))
            image = background
        else:
            image = image.convert("RGB")
        image.thumbnail((1600, 1200), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=84, optimize=True, progressive=True)
        payload = output.getvalue()
    except Exception as exc:
        raise ValueError("Das Bild konnte nicht gelesen oder verarbeitet werden.") from exc

    safe_kind = re.sub(r"[^a-z0-9_-]", "", str(kind).lower())[:20] or "image"
    object_name = f"marketplace/{plugin_id}/{int(time.time() * 1000)}-{safe_kind}-{uuid.uuid4().hex[:8]}.jpg"
    token = str(uuid.uuid4())
    blob = storage.bucket(bucket_name).blob(object_name)
    blob.upload_from_string(payload, content_type="image/jpeg")
    blob.metadata = {"firebaseStorageDownloadTokens": token}
    blob.cache_control = "public,max-age=31536000,immutable"
    blob.patch()
    return (
        f"https://firebasestorage.googleapis.com/v0/b/{quote(bucket_name, safe='')}"
        f"/o/{quote(object_name, safe='')}?alt=media&token={token}"
    )


def publish_plugin(code, author, desc="", actor="Admin", details=None):
    """Veröffentlicht den aktuellen Code und archiviert den vorherigen Stand."""
    info, errors = validate_plugin_code(code)
    if errors:
        raise ValueError(" ".join(errors))
    pid = str(info["id"])
    index_ref = db.reference(f"marketplace/index/{pid}")
    code_ref = db.reference(f"marketplace/code/{pid}")
    old_meta = _dict(index_ref.get())
    old_code = code_ref.get()

    if old_meta and isinstance(old_code, str) and old_code:
        db.reference(f"marketplace/releases/{pid}").push({
            "version": str(old_meta.get("version") or "?")[:30],
            "name": str(old_meta.get("name") or pid)[:60],
            "meta": old_meta,
            "code": old_code,
            "archived_ms": int(time.time() * 1000),
        })

    details = _dict(details)
    now_ms = int(time.time() * 1000)
    meta = dict(old_meta)
    meta.update({
        "name": str(details.get("name") or info.get("name") or pid).strip()[:60],
        "author": str(author or "StreamDex").strip()[:40],
        "version": str(info.get("version", "?"))[:30],
        "desc": str(desc or info.get("description") or "").strip()[:300],
        "sha256": sha256_hex(code),
        "size": len(code.encode("utf-8")),
        "time": int(time.time()),
        "published_by": str(actor)[:60],
        "published_ms": now_ms,
        "updated_ms": now_ms,
    })
    for field in ("category", "long_description", "features", "compatibility", "requirements",
                  "changelog", "cover_image", "screenshots"):
        if field in details:
            meta[field] = details[field]
    meta["category"] = str(meta.get("category") or "Sonstiges")[:40]
    meta["features"] = _text_list(meta.get("features"))
    meta["screenshots"] = [
        url for url in (meta.get("screenshots") if isinstance(meta.get("screenshots"), list) else [])
        if _safe_image_url(url)
    ][:MAX_SCREENSHOTS]
    meta["cover_image"] = _safe_image_url(meta.get("cover_image"))
    meta["long_description"] = str(meta.get("long_description") or meta.get("desc") or "")[:5000]
    meta["compatibility"] = str(meta.get("compatibility") or "StreamDex")[:200]
    meta["requirements"] = str(meta.get("requirements") or "")[:500]
    meta["changelog"] = str(meta.get("changelog") or "")[:2000]

    code_ref.set(code)
    index_ref.set(meta)
    write_admin_audit("Plugin veröffentlicht", "Marktplatz", f"{pid} v{meta['version']}", actor)
    return pid


def update_plugin_metadata(pid, values, actor="Admin"):
    if not ID_RE.fullmatch(str(pid)):
        raise ValueError("Ungültige Plugin-ID.")
    ref = db.reference(f"marketplace/index/{pid}")
    current = _dict(ref.get())
    if not current:
        raise ValueError("Plugin nicht gefunden.")
    values = _dict(values)
    updated = dict(current)
    for field in ("name", "author", "desc", "category", "long_description", "compatibility",
                  "requirements", "changelog", "cover_image", "screenshots", "features"):
        if field in values:
            updated[field] = values[field]
    updated["name"] = str(updated.get("name") or pid).strip()[:60]
    updated["author"] = str(updated.get("author") or "StreamDex").strip()[:40]
    updated["desc"] = str(updated.get("desc") or "").strip()[:300]
    updated["category"] = str(updated.get("category") or "Sonstiges")[:40]
    updated["long_description"] = str(updated.get("long_description") or updated["desc"])[:5000]
    updated["features"] = _text_list(updated.get("features"))
    updated["compatibility"] = str(updated.get("compatibility") or "StreamDex")[:200]
    updated["requirements"] = str(updated.get("requirements") or "")[:500]
    updated["changelog"] = str(updated.get("changelog") or "")[:2000]
    updated["cover_image"] = _safe_image_url(updated.get("cover_image"))
    updated["screenshots"] = [
        url for url in (updated.get("screenshots") if isinstance(updated.get("screenshots"), list) else [])
        if _safe_image_url(url)
    ][:MAX_SCREENSHOTS]
    updated["updated_ms"] = int(time.time() * 1000)
    ref.set(updated)
    write_admin_audit("Plugin-Details aktualisiert", "Marktplatz", pid, actor)
    return updated


def unpublish_plugin(pid, actor="Admin"):
    """Nimmt ein Plugin aus dem Katalog und archiviert auch den zuletzt aktiven Stand."""
    if not ID_RE.fullmatch(str(pid)):
        return
    index_ref = db.reference(f"marketplace/index/{pid}")
    code_ref = db.reference(f"marketplace/code/{pid}")
    current_meta = _dict(index_ref.get())
    current_code = code_ref.get()
    if current_meta and isinstance(current_code, str) and current_code:
        db.reference(f"marketplace/releases/{pid}").push({
            "version": str(current_meta.get("version") or "?")[:30],
            "name": str(current_meta.get("name") or pid)[:60],
            "meta": current_meta,
            "code": current_code,
            "archived_ms": int(time.time() * 1000),
            "reason": "unpublished",
        })
    index_ref.delete()
    code_ref.delete()
    write_admin_audit("Plugin entfernt", "Marktplatz", pid, actor)


def _when(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, TZ).strftime("%d.%m.%Y %H:%M")
    except (TypeError, ValueError, OverflowError, OSError):
        return "—"


def _category_index(value):
    try:
        return CATEGORIES.index(value)
    except ValueError:
        return len(CATEGORIES) - 1


def _upload_details(pid, cover_file, screenshot_files, old_meta=None):
    old_meta = _dict(old_meta)
    result = {}
    if cover_file is not None:
        result["cover_image"] = upload_plugin_image(cover_file, pid, "cover")
    if screenshot_files:
        urls = []
        for number, item in enumerate(screenshot_files[:MAX_SCREENSHOTS], start=1):
            urls.append(upload_plugin_image(item, pid, f"shot-{number}"))
        result["screenshots"] = urls
    else:
        result["screenshots"] = old_meta.get("screenshots") or []
    if "cover_image" not in result:
        result["cover_image"] = old_meta.get("cover_image") or ""
    return result


def render_admin_marketplace(actor="Support"):
    st.markdown("## 🛒 Plugin-Marktplatz")
    st.caption(
        "Veröffentliche Plugins mit Bildern und verständlichen Beschreibungen. "
        "Die öffentlichen Detailseiten zeigen Besuchern Funktionen, Voraussetzungen und Versionsstände."
    )
    st.warning(
        "Python-Plugins können nach der Installation mit weitreichenden Rechten auf dem PC und in StreamDex laufen. "
        "Die Codeprüfung ist nur eine Warnhilfe und keine Sicherheitsgarantie. Prüfe jede Datei vor der Veröffentlichung."
    )
    if not _storage_bucket_name():
        st.info(
            "Bild-Uploads benötigen Firebase Storage. Ergänze in Streamlit Secrets "
            "firebase_storage_bucket = dein-projekt.firebasestorage.app. "
            "Alternativ kannst du eine HTTPS-Bild-URL verwenden."
        )

    published = _dict(db.reference("marketplace/index").get())
    st.markdown("### ⬆️ SDXP-Plugin veröffentlichen oder aktualisieren")
    st.caption("Lade ein StreamDex-Pluginpaket (.sdxp) hoch. Das Paket enthält manifest.json und plugin.py.")
    st.download_button(
        "📦 SDXP-Vorlage herunterladen",
        data=build_sdxp_template(),
        file_name="streamdex-plugin-vorlage.sdxp",
        mime="application/zip",
        key="mp_sdxp_template",
    )
    uploaded = st.file_uploader("StreamDex Pluginpaket (.sdxp)", type=["sdxp"], key="mp_file")
    if uploaded is not None:
        try:
            code, info, manifest = read_sdxp_package(uploaded)
        except ValueError as exc:
            code, info, manifest = "", {}, {}
            st.error(f"SDXP-Paket ungültig: {exc}")
        if code:
            errors = []
            for error in errors:
                st.error(error)
            findings = risky_findings(code)
            if findings:
                st.warning("Auffällig: " + "; ".join(findings))
            if not errors:
                pid = str(info["id"])
                old = _dict(published.get(pid))
                st.info(
                    f"**{info.get('name', pid)}** · ID {pid} · v{info.get('version', '?')} · "
                    f"{round(len(code.encode('utf-8')) / 1024, 1)} KB"
                    + (f" · bisher v{old.get('version', '?')}" if old else " · neues Plugin")
                )
                c1, c2 = st.columns(2)
                with c1:
                    name = st.text_input("Anzeigename", value=str(manifest.get("name") or old.get("name") or info.get("name") or pid), key="mp_name")
                    author = st.text_input("Autor", value=str(manifest.get("author") or old.get("author") or "StreamDex"), key="mp_author", max_chars=40)
                    category = st.selectbox("Kategorie", CATEGORIES, index=_category_index(str(manifest.get("category") or old.get("category") or "Sonstiges")), key="mp_category")
                    short_desc = st.text_input("Kurzbeschreibung", value=str(manifest.get("description") or old.get("desc") or info.get("description") or ""), key="mp_desc", max_chars=300)
                    compatibility = st.text_input("Kompatibilität", value=str(manifest.get("compatibility") or old.get("compatibility") or "StreamDex"), key="mp_compatibility", max_chars=200)
                with c2:
                    long_desc = st.text_area("Ausführliche Beschreibung", value=str(manifest.get("long_description") or old.get("long_description") or old.get("desc") or manifest.get("description") or ""), key="mp_long_desc", height=130, max_chars=5000)
                    features = st.text_area("Funktionen (eine pro Zeile)", value="\n".join(_text_list(manifest.get("features") if "features" in manifest else old.get("features"))), key="mp_features", height=100)
                    requirements = st.text_area("Voraussetzungen / Hinweise", value=str(manifest.get("requirements") or old.get("requirements") or ""), key="mp_requirements", height=70, max_chars=500)
                changelog = st.text_area("Änderungen dieser Version", value="", key="mp_changelog", placeholder="Neu: ...\nVerbessert: ...\nBehoben: ...", max_chars=2000)
                cover_file = st.file_uploader("Titelbild hochladen (JPG, PNG oder WEBP · max. 5 MB)", type=["jpg", "jpeg", "png", "webp"], key="mp_cover")
                screenshot_files = st.file_uploader("Screenshots / weitere Bilder (bis zu 6)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key="mp_screenshots")
                cover_url = st.text_input("Oder Titelbild-URL (HTTPS)", value=str(old.get("cover_image") or ""), key="mp_cover_url")
                if cover_file is not None:
                    st.image(cover_file, caption="Titelbild-Vorschau", width=360)
                elif _safe_image_url(cover_url):
                    st.image(cover_url, caption="Titelbild-Vorschau", width=360)
                with st.expander("Quelltext vor Veröffentlichung ansehen"):
                    st.code(code, language="python")
                if st.button("✅ Plugin-Version veröffentlichen", key="mp_publish", type="primary", disabled=bool(errors)):
                    try:
                        image_details = _upload_details(pid, cover_file, screenshot_files, old)
                        if cover_file is None and _safe_image_url(cover_url):
                            image_details["cover_image"] = _safe_image_url(cover_url)
                        elif cover_file is None and cover_url.strip() and not _safe_image_url(cover_url):
                            raise ValueError("Titelbild-URL muss eine gültige HTTPS-Adresse sein.")
                        details = {
                            **image_details,
                            "name": name,
                            "category": category,
                            "long_description": long_desc,
                            "features": _text_list(features),
                            "compatibility": compatibility,
                            "requirements": requirements,
                            "changelog": changelog,
                        }
                        published_id = publish_plugin(code, author, short_desc, actor, details)
                        st.success(f"„{published_id}“ v{info.get('version', '?')} wurde veröffentlicht.")
                        st.rerun()
                    except Exception as exc:
                        st.error(f"Veröffentlichen fehlgeschlagen: {exc}")

    st.divider()
    st.markdown(f"### ✅ Veröffentlichte Plugins ({len(published)})")
    if not published:
        st.info("Noch keine Plugins veröffentlicht.")
    for pid, raw_meta in sorted(published.items()):
        if not ID_RE.fullmatch(str(pid)):
            continue
        meta = _dict(raw_meta)
        with st.container(border=True):
            left, right = st.columns([1, 3], vertical_alignment="center")
            with left:
                image_url = _safe_image_url(meta.get("cover_image"))
                if image_url:
                    st.image(image_url, use_container_width=True)
                else:
                    st.markdown("### 🧩")
                    st.caption("Noch kein Titelbild")
            with right:
                st.markdown(f"**{meta.get('name', pid)}** · v{meta.get('version', '?')}")
                st.caption(
                    f"{meta.get('category', 'Sonstiges')} · ID {pid} · von {meta.get('author', '?')} · "
                    f"{round(int(meta.get('size') or 0) / 1024, 1)} KB · veröffentlicht {_when(meta.get('published_ms'))}"
                )
                st.write(meta.get("desc") or "Noch keine Kurzbeschreibung hinterlegt.")
                st.caption(f"Öffentliche Detailseite: /?plugin={pid}")

            with st.expander("Beschreibung und Bilder bearbeiten"):
                with st.form(f"mp_edit_{pid}"):
                    e1, e2 = st.columns(2)
                    with e1:
                        edit_name = st.text_input("Anzeigename", value=str(meta.get("name") or pid), key=f"mp_e_name_{pid}")
                        edit_author = st.text_input("Autor", value=str(meta.get("author") or "StreamDex"), key=f"mp_e_author_{pid}")
                        edit_category = st.selectbox("Kategorie", CATEGORIES, index=_category_index(str(meta.get("category") or "Sonstiges")), key=f"mp_e_cat_{pid}")
                        edit_desc = st.text_input("Kurzbeschreibung", value=str(meta.get("desc") or ""), max_chars=300, key=f"mp_e_desc_{pid}")
                        edit_compat = st.text_input("Kompatibilität", value=str(meta.get("compatibility") or "StreamDex"), key=f"mp_e_compat_{pid}")
                    with e2:
                        edit_long = st.text_area("Ausführliche Beschreibung", value=str(meta.get("long_description") or ""), height=120, max_chars=5000, key=f"mp_e_long_{pid}")
                        edit_features = st.text_area("Funktionen (eine pro Zeile)", value="\n".join(_text_list(meta.get("features"))), height=100, key=f"mp_e_features_{pid}")
                        edit_requirements = st.text_area("Voraussetzungen", value=str(meta.get("requirements") or ""), max_chars=500, key=f"mp_e_req_{pid}")
                        edit_changelog = st.text_area("Aktuelle Versionshinweise", value=str(meta.get("changelog") or ""), max_chars=2000, key=f"mp_e_log_{pid}")
                    edit_cover = st.file_uploader("Titelbild ersetzen", type=["jpg", "jpeg", "png", "webp"], key=f"mp_e_cover_{pid}")
                    edit_cover_url = st.text_input("Oder Titelbild-URL (HTTPS)", value=str(meta.get("cover_image") or ""), key=f"mp_e_cover_url_{pid}")
                    edit_shots = st.file_uploader("Screenshots ersetzen (bis zu 6)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key=f"mp_e_shots_{pid}")
                    if st.form_submit_button("💾 Änderungen speichern"):
                        try:
                            image_details = _upload_details(pid, edit_cover, edit_shots, meta)
                            if edit_cover is None and _safe_image_url(edit_cover_url):
                                image_details["cover_image"] = _safe_image_url(edit_cover_url)
                            elif edit_cover is None and edit_cover_url.strip() and not _safe_image_url(edit_cover_url):
                                raise ValueError("Titelbild-URL muss eine gültige HTTPS-Adresse sein.")
                            values = {
                                **image_details, "name": edit_name, "author": edit_author,
                                "category": edit_category, "desc": edit_desc,
                                "long_description": edit_long, "features": _text_list(edit_features),
                                "compatibility": edit_compat, "requirements": edit_requirements,
                                "changelog": edit_changelog,
                            }
                            update_plugin_metadata(pid, values, actor)
                            st.success("Plugin-Informationen gespeichert.")
                            st.rerun()
                        except Exception as exc:
                            st.error(f"Speichern fehlgeschlagen: {exc}")

            with st.expander("Versionshistorie"):
                releases = _dict(db.reference(f"marketplace/releases/{pid}").get())
                if not releases:
                    st.caption("Noch keine ältere Version archiviert. Beim nächsten Update wird die aktuelle Version gesichert.")
                else:
                    for _, release in sorted(
                        releases.items(),
                        key=lambda item: int(_dict(item[1]).get("archived_ms") or 0),
                        reverse=True,
                    ):
                        release = _dict(release)
                        st.markdown(f"**v{release.get('version', '?')}** · archiviert am {_when(release.get('archived_ms'))}")
                        old_log = _dict(release.get("meta")).get("changelog") or "Keine Versionshinweise gespeichert."
                        st.write(old_log)

            if st.button("Aus dem öffentlichen Marktplatz entfernen", key=f"mp_unpub_{pid}"):
                unpublish_plugin(pid, actor)
                st.rerun()
