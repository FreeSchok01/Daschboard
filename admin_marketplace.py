"""Admin-Verwaltung für den StreamDex Plugin-Marktplatz.

Kompatible Client-Daten bleiben unter marketplace/index/<id> und marketplace/code/<id>.
Vorige Versionen werden zusätzlich unter marketplace/releases/<id>/<key> archiviert.
SDXP-Pakete und Marktplatzbilder liegen als Assets in öffentlichen GitHub-Releases; in Firebase bleiben nur Metadaten und Download-URLs.
"""
import ast
import hashlib
import io
import json
import re
import zipfile
import time
from datetime import datetime
from urllib.parse import quote, urlparse
from zoneinfo import ZoneInfo

import httpx
import streamlit as st
from firebase_admin import db

from admin_audit import write_admin_audit

TZ = ZoneInfo("Europe/Berlin")
ID_RE = re.compile(r"^[a-z0-9_]{3,40}$")
MAX_BYTES = 200_000
MAX_SDXP_BYTES = 10 * 1024 * 1024
SDXP1G_MAGIC = b"SDXP1G"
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


def read_sdxp1g_package(upload):
    """Erkennt ein binäres SDXP1G-Paket und gibt es unverändert zurück."""
    if upload is None:
        raise ValueError("Keine SDXP-Datei ausgewählt.")
    raw = upload.getvalue()
    if not raw or len(raw) > MAX_SDXP_BYTES:
        raise ValueError("Eine SDXP-Datei darf maximal 10 MB groß sein.")
    if not raw.startswith(SDXP1G_MAGIC):
        raise ValueError("Das Paket besitzt nicht den erwarteten SDXP1G-Dateikopf.")
    original_name = str(getattr(upload, "name", "plugin.sdxp") or "plugin.sdxp")
    filename = original_name.replace("\\", "/").rsplit("/", 1)[-1]
    stem = filename.rsplit(".", 1)[0]
    suggested_id = re.sub(r"[^a-z0-9_]", "", stem.casefold())
    if not ID_RE.fullmatch(suggested_id) or suggested_id in RESERVED_IDS:
        suggested_id = ""
    return {
        "data": raw,
        "filename": filename[:120],
        "suggested_id": suggested_id,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "size": len(raw),
    }


def _sdxp_display_name(filename):
    stem = str(filename or "StreamDex Plugin").replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]
    stem = re.sub(r"[_-]+", " ", stem).strip()
    return stem.title()[:60] or "StreamDex Plugin"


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


def _github_storage_config():
    """Liest das serverseitige GitHub-Token und das Ziel-Repository aus Streamlit Secrets."""
    token = ""
    repository = "FreeSchok01/Daschboard"
    try:
        github_cfg = st.secrets.get("github", {})
        if not hasattr(github_cfg, "get"):
            github_cfg = {}
        token = str(github_cfg.get("token") or st.secrets.get("github_token") or "").strip()
        repository = str(
            github_cfg.get("repository")
            or st.secrets.get("github_repository")
            or repository
        ).strip()
    except Exception:
        return "", repository

    if not re.fullmatch(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", repository):
        raise RuntimeError("Das GitHub-Repository in Streamlit Secrets ist ungültig.")
    return token, repository


def _github_api_request(method, url, expected=(200,), **kwargs):
    """Führt einen authentifizierten GitHub-API-Aufruf aus und liefert sichere Diagnosen."""
    token, repository = _github_storage_config()
    if not token:
        raise RuntimeError(
            "GitHub-Dateispeicher ist noch nicht eingerichtet. Ergänze in Streamlit Secrets "
            "unter [github] ein Token mit Contents-Berechtigung (Read and write)."
        )
    if not str(url).startswith("https://"):
        url = f"https://api.github.com/repos/{repository}/{str(url).lstrip('/')}"
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "StreamDex-Marketplace",
    }
    supplied_headers = kwargs.pop("headers", {})
    headers.update(supplied_headers)
    try:
        response = httpx.request(method, url, headers=headers, timeout=60, **kwargs)
    except httpx.HTTPError as exc:
        raise RuntimeError("GitHub-Dateispeicher ist momentan nicht erreichbar.") from exc

    if response.status_code not in expected:
        message = ""
        documentation_url = ""
        try:
            payload = response.json()
            if isinstance(payload, dict):
                message = str(payload.get("message") or "").strip()
                documentation_url = str(payload.get("documentation_url") or "").strip()
        except (ValueError, AttributeError):
            pass

        # Nur den Endpunktpfad anzeigen, niemals Auth-Header oder Token.
        parsed_url = urlparse(url)
        endpoint = parsed_url.path or "/"
        accepted_permissions = str(
            response.headers.get("X-Accepted-GitHub-Permissions")
            or response.headers.get("X-Accepted-OAuth-Scopes")
            or ""
        ).strip()
        rate_remaining = str(response.headers.get("X-RateLimit-Remaining") or "").strip()
        retry_after = str(response.headers.get("Retry-After") or "").strip()

        if response.status_code == 401:
            detail = message or "GitHub hat das Token nicht akzeptiert. Prüfe, ob es abgelaufen oder widerrufen wurde."
        elif response.status_code == 403:
            if rate_remaining == "0" or "rate limit" in message.casefold():
                detail = message or "GitHub hat das API-Ratelimit erreicht."
                if retry_after:
                    detail += f" Retry-After: {retry_after} Sekunden."
            elif "resource not accessible by personal access token" in message.casefold():
                detail = (
                    "Das Token ist gültig, darf diesen Repository-Endpunkt aber nicht beschreiben. "
                    "Prüfe Repository-Zugriff und Contents: Read and write."
                )
            elif "must have push access" in message.casefold():
                detail = "Das GitHub-Konto hinter dem Token hat keinen Schreibzugriff auf das Ziel-Repository."
            else:
                detail = message or "GitHub hat den Zugriff verweigert."
        elif response.status_code == 404:
            detail = message or "Repository oder Release nicht gefunden."
        else:
            detail = message or response.reason_phrase or "Unbekannter GitHub-API-Fehler."

        if accepted_permissions:
            detail += f" Von GitHub akzeptierte/benötigte Berechtigungen: {accepted_permissions}."
        if documentation_url.startswith("https://docs.github.com/"):
            detail += f" Dokumentation: {documentation_url}"

        raise RuntimeError(
            f"GitHub-Dateispeicher meldet HTTP {response.status_code} "
            f"bei {str(method).upper()} {endpoint}: {detail[:700]}"
        )
    return response

def _ensure_github_release(tag, title, body):
    """Findet oder erstellt ein GitHub-Release für Marketplace-Dateien."""
    encoded_tag = quote(str(tag), safe="")
    lookup = _github_api_request(
        "GET", f"releases/tags/{encoded_tag}", expected=(200, 404)
    )
    if lookup.status_code == 200:
        return lookup.json()
    created = _github_api_request(
        "POST",
        "releases",
        expected=(201,),
        json={
            "tag_name": tag,
            "name": title[:120],
            "body": body[:5000],
            "draft": False,
            "prerelease": False,
        },
    ).json()
    if not created.get("upload_url") or not created.get("id"):
        raise RuntimeError("GitHub hat kein gültiges Release für den Datei-Upload zurückgegeben.")
    return created


def _upload_github_release_asset(payload, tag, filename, content_type, title, body):
    """Lädt ein Asset in ein öffentliches GitHub-Release und gibt dessen Download-URL zurück."""
    if not isinstance(payload, (bytes, bytearray)) or not payload:
        raise ValueError("Die hochzuladende Datei ist leer.")
    release = _ensure_github_release(tag, title, body)
    for asset in release.get("assets", []):
        if (
            asset.get("name") == filename
            and asset.get("state", "uploaded") == "uploaded"
            and int(asset.get("size") or -1) == len(payload)
            and asset.get("browser_download_url")
        ):
            return str(asset["browser_download_url"])

    upload_url = str(release.get("upload_url") or "").split("{", 1)[0]
    if not upload_url.startswith("https://uploads.github.com/"):
        raise RuntimeError("GitHub hat keine gültige Asset-Upload-Adresse zurückgegeben.")
    uploaded = _github_api_request(
        "POST",
        upload_url,
        expected=(201,),
        params={"name": filename},
        content=bytes(payload),
        headers={"Content-Type": content_type},
    ).json()
    download_url = str(uploaded.get("browser_download_url") or "")
    if not download_url.startswith("https://github.com/"):
        raise RuntimeError("GitHub hat keine öffentliche Download-Adresse für das Asset zurückgegeben.")
    return download_url

def upload_plugin_image(upload, plugin_id, kind="image"):
    """Optimiert ein Bild und speichert es als Asset in einem öffentlichen GitHub-Release."""
    if not upload:
        return ""
    if not ID_RE.fullmatch(str(plugin_id)):
        raise ValueError("Ungültige Plugin-ID.")
    raw = upload.getvalue()
    if not raw or len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("Ein Bild darf maximal 5 MB groß sein.")
    if str(getattr(upload, "type", "")).lower() not in ("image/jpeg", "image/png", "image/webp"):
        raise ValueError("Erlaubt sind JPG-, PNG- und WEBP-Bilder.")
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
    digest = hashlib.sha256(payload).hexdigest()
    filename = f"{safe_kind}-{digest[:12]}.jpg"
    tag = f"streamdex-marketplace-assets-{plugin_id}"
    return _upload_github_release_asset(
        payload,
        tag,
        filename,
        "image/jpeg",
        f"StreamDex Marketplace Assets · {plugin_id}",
        "Optimierte Titelbilder und Screenshots für den StreamDex Plugin-Marktplatz.",
    )

def upload_plugin_package(upload, plugin_id, version):
    """Speichert ein SDXP1G-Paket unverändert als Asset in einem GitHub-Release."""
    package = read_sdxp1g_package(upload)
    if not ID_RE.fullmatch(str(plugin_id)) or str(plugin_id) in RESERVED_IDS:
        raise ValueError("Ungültige Plugin-ID.")
    version = str(version or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,29}", version):
        raise ValueError("Ungültige Versionsnummer. Erlaubt sind Buchstaben, Zahlen, Punkt, Unterstrich, + und -.")

    safe_version = re.sub(r"[^A-Za-z0-9._+-]", "_", version)[:30]
    safe_filename = re.sub(r"[^A-Za-z0-9._-]", "_", package["filename"])[:100]
    if not safe_filename.lower().endswith(".sdxp"):
        safe_filename = f"{plugin_id}-{safe_version}.sdxp"
    digest = package["sha256"]
    release_tag = f"streamdex-sdxp-{plugin_id}-{safe_version}-{digest[:12]}"
    package_url = _upload_github_release_asset(
        package["data"],
        release_tag,
        safe_filename,
        "application/vnd.streamdex.sdxp",
        f"StreamDex Plugin {plugin_id} · v{safe_version}",
        (
            f"Originales SDXP1G-Paket für StreamDex.\n\n"
            f"Plugin: {plugin_id}\nVersion: {safe_version}\n"
            f"SHA-256: {digest}\nDateigröße: {package['size']} Bytes"
        ),
    )
    return {
        "package_url": package_url,
        "package_name": safe_filename,
        "package_sha256": digest,
        "package_size": package["size"],
        "package_format": "SDXP1G",
        "package_storage": "github_release",
        "package_release_tag": release_tag,
    }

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

    if old_meta and (isinstance(old_code, str) and old_code or old_meta.get("package_url")):
        db.reference(f"marketplace/releases/{pid}").push({
            "version": str(old_meta.get("version") or "?")[:30],
            "name": str(old_meta.get("name") or pid)[:60],
            "meta": old_meta,
            "code": old_code if isinstance(old_code, str) and old_code else None,
            "archived_ms": int(time.time() * 1000),
        })

    details = _dict(details)
    now_ms = int(time.time() * 1000)
    meta = dict(old_meta)
    for package_field in (
        "package_url", "package_name", "package_sha256", "package_size",
        "package_format", "plugin_format", "package_storage", "package_release_tag",
    ):
        meta.pop(package_field, None)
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


def publish_sdxp_binary(upload, pid, version, author, desc="", actor="Admin", details=None):
    """Veröffentlicht eine originale SDXP1G-Datei, ohne sie zu entschlüsseln oder umzuschreiben."""
    pid = str(pid or "").strip().lower()
    if not ID_RE.fullmatch(pid) or pid in RESERVED_IDS:
        raise ValueError("Ungültige oder reservierte Plugin-ID.")
    version = str(version or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,29}", version):
        raise ValueError("Ungültige Versionsnummer.")
    package_details = upload_plugin_package(upload, pid, version)
    index_ref = db.reference(f"marketplace/index/{pid}")
    code_ref = db.reference(f"marketplace/code/{pid}")
    old_meta = _dict(index_ref.get())
    old_code = code_ref.get()
    now_ms = int(time.time() * 1000)

    if old_meta and (isinstance(old_code, str) and old_code or old_meta.get("package_url")):
        db.reference(f"marketplace/releases/{pid}").push({
            "version": str(old_meta.get("version") or "?")[:30],
            "name": str(old_meta.get("name") or pid)[:60],
            "meta": old_meta,
            "code": old_code if isinstance(old_code, str) and old_code else None,
            "archived_ms": now_ms,
        })

    details = _dict(details)
    meta = dict(old_meta)
    meta.update({
        **package_details,
        "name": str(details.get("name") or pid).strip()[:60],
        "author": str(author or "StreamDex").strip()[:40],
        "version": version,
        "desc": str(desc or "").strip()[:300],
        "sha256": package_details["package_sha256"],
        "size": package_details["package_size"],
        "time": int(time.time()),
        "published_by": str(actor)[:60],
        "published_ms": now_ms,
        "updated_ms": now_ms,
        "plugin_format": "SDXP1G",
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

    # Alte Klartext-Quelle nicht als aktuelle Version ausliefern.
    code_ref.delete()
    index_ref.set(meta)
    write_admin_audit("SDXP1G-Plugin veröffentlicht", "Marktplatz", f"{pid} v{version}", actor)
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
    if current_meta and (isinstance(current_code, str) and current_code or current_meta.get("package_url")):
        db.reference(f"marketplace/releases/{pid}").push({
            "version": str(current_meta.get("version") or "?")[:30],
            "name": str(current_meta.get("name") or pid)[:60],
            "meta": current_meta,
            "code": current_code if isinstance(current_code, str) and current_code else None,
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
    if not _github_storage_config()[0]:
        st.info(
            "SDXP-Dateien und hochgeladene Marktplatzbilder werden über GitHub-Releases gespeichert. "
            "Für Uploads fehlt noch das GitHub-Token in Streamlit Secrets. "
            "Du kannst Titelbilder alternativ über eine HTTPS-URL einbinden."
        )
        with st.expander("GitHub-Dateispeicher einrichten"):
            st.markdown(
                "Erstelle ein Fine-grained Personal Access Token nur für "
                "[FreeSchok01/Daschboard](https://github.com/FreeSchok01/Daschboard) "
                "mit **Contents: Read and write** und hinterlege es hier:"
            )
            st.code(
                '[github]\ntoken = "github_pat_DEIN_TOKEN"\n'
                'repository = "FreeSchok01/Daschboard"',
                language="toml",
            )
            st.caption("Das Token bleibt serverseitig in Streamlit Secrets und wird nicht veröffentlicht.")

    published = _dict(db.reference("marketplace/index").get())
    st.markdown("### ⬆️ SDXP-Plugin veröffentlichen oder aktualisieren")
    st.caption(
        "Originale SDXP1G-Dateien (.sdxp) werden unverändert übernommen. "
        "Das ältere ZIP-Format für Python-Quelltext bleibt ebenfalls verfügbar."
    )
    st.download_button(
        "📦 Legacy-ZIP-Vorlage für Python-Plugins herunterladen",
        data=build_sdxp_template(),
        file_name="streamdex-python-plugin-legacy.zip",
        mime="application/zip",
        key="mp_sdxp_template",
    )
    uploaded = st.file_uploader(
        "StreamDex Pluginpaket (.sdxp oder Legacy .zip)",
        type=["sdxp", "zip"],
        key="mp_file",
    )
    if uploaded is not None:
        try:
            raw_package = uploaded.getvalue()
            if not raw_package or len(raw_package) > MAX_SDXP_BYTES:
                raise ValueError("Eine SDXP-Datei darf maximal 10 MB groß sein.")
            is_binary_sdxp = raw_package.startswith(SDXP1G_MAGIC)
            if is_binary_sdxp:
                package_info = read_sdxp1g_package(uploaded)
                code, info, manifest = "", {}, {}
                suggested_id = package_info["suggested_id"]
                package_size = package_info["size"]
            else:
                code, info, manifest = read_sdxp_package(uploaded)
                suggested_id = info["id"]
                package_size = len(code.encode("utf-8"))
            package_error = ""
        except ValueError as exc:
            raw_package = b""
            package_info = {}
            code, info, manifest = "", {}, {}
            suggested_id = ""
            package_size = 0
            package_error = str(exc)
            st.error(f"SDXP-Paket ungültig: {package_error}")

        if not package_error:
            file_key = hashlib.sha256(raw_package).hexdigest()[:10]
            default_pid = suggested_id or str(info.get("id") or "")
            if is_binary_sdxp:
                pid_input = st.text_input(
                    "Plugin-ID (a-z, 0-9 und _)",
                    value=default_pid,
                    key=f"mp_pid_{file_key}",
                    max_chars=40,
                )
                pid = pid_input.strip().lower()
            else:
                pid = str(info["id"])
                st.caption(f"Plugin-ID aus dem ZIP-Paket: {pid}")
            old = _dict(published.get(pid))
            errors = []
            if not ID_RE.fullmatch(pid):
                errors.append("Die Plugin-ID muss 3 bis 40 Zeichen lang sein und darf nur a-z, 0-9 und _ enthalten.")
            elif pid in RESERVED_IDS:
                errors.append("Diese Plugin-ID ist für ein fest eingebautes StreamDex-Modul reserviert.")

            if is_binary_sdxp:
                version = st.text_input(
                    "Plugin-Version",
                    value=str(old.get("version") or "1.0.0"),
                    key=f"mp_version_{file_key}",
                    max_chars=30,
                ).strip()
                if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,29}", version):
                    errors.append("Die Versionsnummer ist ungültig.")
                suggested_name = old.get("name") or _sdxp_display_name(package_info["filename"])
                author_default = old.get("author") or "StreamDex"
                desc_default = old.get("desc") or ""
                category_default = old.get("category") or "Sonstiges"
                compatibility_default = old.get("compatibility") or "StreamDex"
                long_default = old.get("long_description") or desc_default
                features_default = old.get("features") or []
                requirements_default = old.get("requirements") or ""
                st.info(
                    f"**Binäres SDXP1G erkannt** · {package_info['filename']} · "
                    f"{package_size / 1024:.1f} KB · SHA-256 {package_info['sha256'][:16]}…"
                )
                st.warning(
                    "Dieses SDXP1G-Paket wird unverändert gespeichert. Das Dashboard kann seinen Inhalt "
                    "nicht entschlüsseln oder statisch auf Quelltext prüfen. Veröffentliche nur Dateien aus "
                    "vertrauenswürdiger Quelle."
                )
            else:
                version = str(info.get("version") or "?")
                suggested_name = manifest.get("name") or old.get("name") or info.get("name") or pid
                author_default = manifest.get("author") or old.get("author") or "StreamDex"
                desc_default = manifest.get("description") or old.get("desc") or info.get("description") or ""
                category_default = manifest.get("category") or old.get("category") or "Sonstiges"
                compatibility_default = manifest.get("compatibility") or old.get("compatibility") or "StreamDex"
                long_default = manifest.get("long_description") or old.get("long_description") or old.get("desc") or manifest.get("description") or ""
                features_default = manifest.get("features") if "features" in manifest else old.get("features")
                requirements_default = manifest.get("requirements") or old.get("requirements") or ""
                st.info(
                    f"**{info.get('name', pid)}** · ID {pid} · v{version} · "
                    f"{package_size / 1024:.1f} KB Quelltext"
                    + (f" · bisher v{old.get('version', '?')}" if old else " · neues Plugin")
                )
                findings = risky_findings(code)
                if findings:
                    st.warning("Auffällig: " + "; ".join(findings))

            if errors:
                for error in errors:
                    st.error(error)

            c1, c2 = st.columns(2)
            with c1:
                name = st.text_input("Anzeigename", value=str(suggested_name), key=f"mp_name_{file_key}")
                author = st.text_input("Autor", value=str(author_default), key=f"mp_author_{file_key}", max_chars=40)
                category = st.selectbox("Kategorie", CATEGORIES, index=_category_index(str(category_default)), key=f"mp_category_{file_key}")
                short_desc = st.text_input("Kurzbeschreibung", value=str(desc_default), key=f"mp_desc_{file_key}", max_chars=300)
                compatibility = st.text_input("Kompatibilität", value=str(compatibility_default), key=f"mp_compatibility_{file_key}", max_chars=200)
            with c2:
                long_desc = st.text_area("Ausführliche Beschreibung", value=str(long_default), key=f"mp_long_desc_{file_key}", height=130, max_chars=5000)
                features = st.text_area("Funktionen (eine pro Zeile)", value="\n".join(_text_list(features_default)), key=f"mp_features_{file_key}", height=100)
                requirements = st.text_area("Voraussetzungen / Hinweise", value=str(requirements_default), key=f"mp_requirements_{file_key}", height=70, max_chars=500)
            changelog = st.text_area("Änderungen dieser Version", value="", key=f"mp_changelog_{file_key}", placeholder="Neu: ...\nVerbessert: ...\nBehoben: ...", max_chars=2000)
            cover_file = st.file_uploader("Titelbild hochladen (JPG, PNG oder WEBP · max. 5 MB)", type=["jpg", "jpeg", "png", "webp"], key=f"mp_cover_{file_key}")
            screenshot_files = st.file_uploader("Screenshots / weitere Bilder (bis zu 6)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True, key=f"mp_screenshots_{file_key}")
            cover_url = st.text_input("Oder Titelbild-URL (HTTPS)", value=str(old.get("cover_image") or ""), key=f"mp_cover_url_{file_key}")
            if cover_file is not None:
                st.image(cover_file, caption="Titelbild-Vorschau", width=360)
            elif _safe_image_url(cover_url):
                st.image(cover_url, caption="Titelbild-Vorschau", width=360)

            if is_binary_sdxp:
                with st.expander("Technische Paketinformationen"):
                    st.code("SDXP1G", language="text")
                    st.write(f"Dateigröße: {package_size:,} Bytes")
                    st.write(f"SHA-256: {package_info['sha256']}")
            else:
                with st.expander("Quelltext vor Veröffentlichung ansehen"):
                    st.code(code, language="python")

            if st.button("✅ Plugin-Version veröffentlichen", key=f"mp_publish_{file_key}", type="primary", disabled=bool(errors)):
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
                    if is_binary_sdxp:
                        published_id = publish_sdxp_binary(uploaded, pid, version, author, short_desc, actor, details)
                    else:
                        published_id = publish_plugin(code, author, short_desc, actor, details)
                    st.success(f"„{published_id}“ v{version} wurde veröffentlicht.")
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
