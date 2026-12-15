"""Öffentlicher Plugin-Marktplatz für StreamDex."""
import re
from datetime import datetime
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

import streamlit as st
from firebase_admin import db

TZ = ZoneInfo("Europe/Berlin")
ID_RE = re.compile(r"^[a-z0-9_]{3,40}$")


def _dict(value):
    return value if isinstance(value, dict) else {}


def _safe_image_url(value):
    value = str(value or "").strip()
    parsed = urlparse(value)
    return value if parsed.scheme == "https" and parsed.netloc else ""


def _safe_package_url(value):
    """Erlaubt bisherige Firebase-Downloads und öffentliche GitHub-Release-Assets."""
    value = str(value or "").strip()
    parsed = urlparse(value)
    if parsed.scheme != "https":
        return ""
    host = parsed.netloc.lower()
    if host == "firebasestorage.googleapis.com" and parsed.path.startswith("/v0/b/"):
        return value
    if host == "github.com" and re.match(
        r"^/[^/]+/[^/]+/releases/download/[^/]+/[^/]+$", parsed.path
    ):
        return value
    return ""


def _when(ms):
    try:
        return datetime.fromtimestamp(int(ms) / 1000, TZ).strftime("%d.%m.%Y")
    except (TypeError, ValueError, OverflowError, OSError):
        return "—"


def load_public_plugins():
    """Lädt ausschließlich veröffentlichte Metadaten, niemals Plugin-Quelltext."""
    try:
        raw = db.reference("marketplace/index").get()
    except Exception:
        raw = None
    raw = _dict(raw)
    plugins = []
    for plugin_id, value in raw.items():
        if not ID_RE.fullmatch(str(plugin_id)) or not isinstance(value, dict):
            continue
        meta = dict(value)
        meta["id"] = str(plugin_id)
        meta["name"] = str(meta.get("name") or plugin_id)[:80]
        meta["version"] = str(meta.get("version") or "?")[:30]
        meta["author"] = str(meta.get("author") or "StreamDex")[:60]
        meta["category"] = str(meta.get("category") or "Sonstiges")[:40]
        meta["desc"] = str(meta.get("desc") or "")[:300]
        meta["long_description"] = str(meta.get("long_description") or meta["desc"])[:5000]
        meta["cover_image"] = _safe_image_url(meta.get("cover_image"))
        meta["package_url"] = _safe_package_url(meta.get("package_url"))
        meta["package_name"] = str(meta.get("package_name") or f"{plugin_id}.sdxp")[:120]
        meta["package_format"] = str(meta.get("package_format") or "")[:30]
        try:
            meta["package_size"] = max(0, int(meta.get("package_size") or 0))
        except (TypeError, ValueError):
            meta["package_size"] = 0
        shots = meta.get("screenshots") if isinstance(meta.get("screenshots"), list) else []
        meta["screenshots"] = [url for url in map(_safe_image_url, shots) if url][:6]
        features = meta.get("features") if isinstance(meta.get("features"), list) else []
        meta["features"] = [str(item)[:120] for item in features[:30] if str(item).strip()]
        plugins.append(meta)
    return sorted(plugins, key=lambda item: int(item.get("published_ms") or 0), reverse=True)


def render_public_marketplace():
    st.markdown("# 🧩 StreamDex Plugin-Marktplatz")
    st.markdown(
        "Entdecke Erweiterungen für StreamDex. Auf jeder Plugin-Seite findest du eine Beschreibung, "
        "Bilder, Funktionen, Voraussetzungen und den aktuellen Versionsstand."
    )
    plugins = load_public_plugins()
    if not plugins:
        st.info("Aktuell sind noch keine Plugins öffentlich veröffentlicht.")
        return

    categories = sorted({item["category"] for item in plugins})
    filter_col, search_col = st.columns([1, 2])
    with filter_col:
        selected_category = st.selectbox("Kategorie", ["Alle Kategorien"] + categories)
    with search_col:
        query = st.text_input("Plugin suchen", placeholder="Name, Beschreibung oder Funktion …")

    query = query.strip().casefold()
    visible = []
    for item in plugins:
        if selected_category != "Alle Kategorien" and item["category"] != selected_category:
            continue
        searchable = " ".join([
            item["name"], item["desc"], item["long_description"], item["category"],
            item["author"], " ".join(item["features"]),
        ]).casefold()
        if query and query not in searchable:
            continue
        visible.append(item)

    st.caption(f"{len(visible)} von {len(plugins)} Plugins")
    if not visible:
        st.info("Keine Plugins für diese Suche gefunden.")
        return

    columns = st.columns(3)
    for index, item in enumerate(visible):
        with columns[index % 3]:
            with st.container(border=True):
                if item["cover_image"]:
                    st.image(item["cover_image"], use_container_width=True)
                else:
                    st.markdown("### 🧩")
                st.markdown(f"**{item['name']}**")
                st.caption(f"{item['category']} · Version {item['version']}")
                st.write(item["desc"] or "Noch keine Beschreibung hinterlegt.")
                st.caption(f"Entwickelt von {item['author']}")
                st.link_button(
                    "Plugin ansehen",
                    f"/?plugin={item['id']}",
                    use_container_width=True,
                )


def render_public_plugin_detail(plugin_id):
    if not ID_RE.fullmatch(str(plugin_id or "")):
        st.error("Diese Plugin-Adresse ist ungültig.")
        st.link_button("Zum Plugin-Marktplatz", "/?plugins=1")
        return

    meta = _dict(db.reference(f"marketplace/index/{plugin_id}").get())
    if not meta:
        st.markdown("# Plugin nicht gefunden")
        st.info("Dieses Plugin ist nicht mehr öffentlich verfügbar oder wurde noch nicht veröffentlicht.")
        st.link_button("Zum Plugin-Marktplatz", "/?plugins=1")
        return

    name = str(meta.get("name") or plugin_id)
    version = str(meta.get("version") or "?")
    author = str(meta.get("author") or "StreamDex")
    category = str(meta.get("category") or "Sonstiges")
    cover = _safe_image_url(meta.get("cover_image"))
    description = str(meta.get("long_description") or meta.get("desc") or "Noch keine ausführliche Beschreibung hinterlegt.")
    features = meta.get("features") if isinstance(meta.get("features"), list) else []
    screenshots = meta.get("screenshots") if isinstance(meta.get("screenshots"), list) else []

    st.link_button("← Alle Plugins", "/?plugins=1")
    st.markdown(f"# {name}")
    st.caption(f"{category} · Version {version} · von {author}")
    left, right = st.columns([1.2, 1], gap="large")
    with left:
        if cover:
            st.image(cover, use_container_width=True)
        else:
            st.markdown("## 🧩")
        st.markdown(description)
    with right:
        st.markdown("### Plugin-Informationen")
        st.markdown(f"**Aktuelle Version:** {version}")
        st.markdown(f"**Kategorie:** {category}")
        st.markdown(f"**Entwickler:** {author}")
        st.markdown(f"**Kompatibilität:** {str(meta.get('compatibility') or 'StreamDex')}")
        st.markdown(f"**Veröffentlicht:** {_when(meta.get('published_ms'))}")
        st.markdown(f"**Plugin-ID:** {plugin_id}")
        package_url = _safe_package_url(meta.get("package_url"))
        if package_url:
            st.link_button(
                "📦 SDXP-Paket herunterladen",
                package_url,
                use_container_width=True,
            )
            package_size = int(meta.get("package_size") or meta.get("size") or 0)
            st.caption(
                f"{str(meta.get('package_name') or f'{plugin_id}.sdxp')} · "
                f"{package_size / 1024:.1f} KB · {str(meta.get('package_format') or 'SDXP')}"
            )
        requirements = str(meta.get("requirements") or "").strip()
        if requirements:
            st.markdown("**Voraussetzungen / Hinweise**")
            st.write(requirements)

    st.divider()
    st.markdown("## Funktionen")
    if features:
        for feature in features[:30]:
            st.markdown(f"- {feature}")
    else:
        st.caption("Für dieses Plugin wurden noch keine einzelnen Funktionen angegeben.")

    changelog = str(meta.get("changelog") or "").strip()
    if changelog:
        st.markdown("## Änderungen in Version " + version)
        st.write(changelog)

    safe_shots = [url for url in map(_safe_image_url, screenshots) if url][:6]
    if safe_shots:
        st.divider()
        st.markdown("## Bilder und Einblicke")
        shot_columns = st.columns(min(3, len(safe_shots)))
        for index, url in enumerate(safe_shots):
            with shot_columns[index % len(shot_columns)]:
                st.image(url, use_container_width=True)

    st.divider()
    st.warning(
        "Sicherheitshinweis: Ein StreamDex-Plugin kann nach der Installation Code auf deinem PC ausführen. "
        "Installiere nur Erweiterungen von Entwicklern, denen du vertraust, und prüfe die Beschreibung sowie die Herkunft."
    )
    st.link_button("Weitere Plugins entdecken", "/?plugins=1")
