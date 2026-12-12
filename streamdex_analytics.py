"""Publishes privacy-safe StreamDex account totals for the external Analytics watcher.

Only aggregate counters are written to the public Firebase node. No Twitch IDs,
usernames, tokens, licenses, device IDs or per-user activity are exported.
"""
import threading
import time
from datetime import datetime, timezone

from firebase_admin import db

PUBLIC_NODE = "streamdex_public_analytics"
PUBLISH_INTERVAL_SECONDS = 30
ONLINE_STALE_MS = 150_000
_LOCK = threading.Lock()
_STARTED = False


def _dict(value):
    return value if isinstance(value, dict) else {}


def _number(value):
    try:
        return int(float(value))
    except (TypeError, ValueError, OverflowError):
        return 0


def collect_streamdex_analytics():
    """Mirror the Dashboard's Nutzer & Accounts aggregation without exporting identities."""
    presence = _dict(db.reference("presence").get())
    web_auth = _dict(db.reference("streamdex_web_auth").get())
    stats = _dict(db.reference("stats").get())
    game_flags = _dict(db.reference("game_flags/streamers").get())
    beta = _dict(db.reference("shop/beta").get())

    # Same account union used by admin_users._read_user_index().
    user_ids = set(presence) | set(web_auth) | set(stats) | set(game_flags) | set(beta)
    now_ms = int(time.time() * 1000)
    online = active_24h = active_7d = active_30d = 0

    for tid in user_ids:
        record = _dict(presence.get(tid))
        last_seen = _number(record.get("last_seen"))
        age_ms = now_ms - last_seen if last_seen > 0 else None

        # Same 150-second heartbeat rule as the Dashboard's online status.
        if record.get("status") == "online" and age_ms is not None and age_ms <= ONLINE_STALE_MS:
            online += 1
        if age_ms is not None:
            if age_ms <= 24 * 60 * 60 * 1000:
                active_24h += 1
            if age_ms <= 7 * 24 * 60 * 60 * 1000:
                active_7d += 1
            if age_ms <= 30 * 24 * 60 * 60 * 1000:
                active_30d += 1

    updated_ms = now_ms
    return {
        "schema_version": 1,
        "users": len(user_ids),
        "online": online,
        "offline": max(0, len(user_ids) - online),
        "active_24h": active_24h,
        "active_7d": active_7d,
        "active_30d": active_30d,
        "online_threshold_seconds": ONLINE_STALE_MS // 1000,
        "updated_at": updated_ms,
        "updated_at_iso": datetime.fromtimestamp(updated_ms / 1000, timezone.utc).isoformat(),
    }


def publish_streamdex_analytics_once():
    """Write one aggregate snapshot; Firebase Admin SDK stays server-side."""
    snapshot = collect_streamdex_analytics()
    db.reference(PUBLIC_NODE).set(snapshot)
    return snapshot


def _publisher_loop():
    while True:
        try:
            publish_streamdex_analytics_once()
        except Exception as exc:
            # Do not log account data or credentials.
            print(f"StreamDex Analytics Publisher: Aktualisierung fehlgeschlagen ({type(exc).__name__})")
        time.sleep(PUBLISH_INTERVAL_SECONDS)


def start_streamdex_analytics_publisher():
    """Start one process-wide daemon publisher after Firebase initialization."""
    global _STARTED
    with _LOCK:
        if _STARTED:
            return
        _STARTED = True
        thread = threading.Thread(
            target=_publisher_loop,
            name="streamdex-analytics-publisher",
            daemon=True,
        )
        thread.start()
