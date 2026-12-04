"""StreamDex licence shop: single games, bundles, subscriptions, lifetime licences and Free Week access."""
import calendar
import html
import re
import secrets
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from decimal import Decimal
from urllib.parse import urlencode, urlparse

import pandas as pd
import requests
import streamlit as st
from firebase_admin import db


class _Skip(Exception):
    pass


PRICES = {"slot": 2.99, "megaslot": 3.99, "steal": 1.99, "raffel": 1.99, "gambel": 1.99, "hilo": 1.99, "raffle": 1.99,
          "fishing": 4.99, "mining": 3.49, "farming": 4.49, "race": 2.99, "arena": 5.99}
DESC = {"slot": "Der Klassiker: Walzen drehen, Coins gewinnen.", "megaslot": "Großes Raster, mehrere Gewinnlinien, Jackpot.",
        "steal": "Viewer klauen sich gegenseitig Coins. Chaos garantiert.", "raffel": "Lose kaufen und Punkte-Raffel im Chat.",
        "gambel": "Einsatz rein, Glück testen – schnell und simpel.", "hilo": "Höher oder tiefer? Kartenspiel im Chat.",
        "raffle": "Punkte-Verlosung mit !join für die ganze Community.", "fishing": "Angeln, Aquarium & Kraken mit Ruten und Gewässern.",
        "mining": "Minen mit !mine – Erze sammeln und aufsteigen.", "farming": "Pflanzen, wachsen lassen, ernten, Level aufsteigen.",
        "race": "Sim-Racing-Rennen im Chat mit Overlay.", "arena": "Duelle, Pets, Reittiere, Skins und Hausbau in der Arena."}
PACKS = {
    "pack_casino": ("🎰 Casino-Pack", "Slot, Mega Slot, Gambel, Hi-Lo & Raffel: alles fürs Glücksspiel im Chat.", ["slot", "megaslot", "gambel", "hilo", "raffel"], 9.99),
    "pack_abenteuer": ("🌾 Abenteuer-Pack", "Angeln, Minen & Farm: Fortschritt und Sammeln für deine Community.", ["fishing", "mining", "farming"], 9.99),
    "pack_action": ("⚔️ Action-Pack", "Arena, Taschenraub, Sim Racing & Punkte-Raffle.", ["arena", "steal", "race", "raffle"], 9.99),
    "pack_komplett": ("👑 Komplett-Pack", "Alle 12 Games auf einmal: der beste Preis.", list(PRICES), 24.99),
}



# v6 shop catalogue: product IDs stay stable; access is granted by feature IDs.
FEATURE_LABELS = {
    "game.arena": "2D-Viewer-Arena", "game.mining": "Minen", "game.hilo": "Hi-Lo",
    "game.slot": "Slot Machine", "game.megaslot": "Mega Slot", "game.fishing": "Angel Game",
    "game.farming": "Farm Game", "game.race": "Sim Racing",
    "heist.bank": "Bank Heist", "heist.train": "Zug-Überfall", "heist.treasure": "Schatzkarte",
    "heist.casino": "Casino-Einbruch", "heist.jail": "Gefängnis", "heist.breakout": "Gefängnisausbruch",
    "heist.gangs": "Banden", "heist.safecracker": "Safe-Knacker", "heist.pickpocket": "Taschenraub",
    "legacy.raffel": "Alte Punkte-Raffel", "legacy.gambel": "Altes Gambel-Spiel", "legacy.raffle": "Altes Punkte-Raffle",
    "progress.daily_quests": "Tagesquests", "progress.weekly_quests": "Wochenquests",
    "progress.achievements": "Erfolge", "progress.pets": "Haustiere", "progress.album": "Sammelalbum",
    "progress.levels": "Fortschritt & Level", "progress.daily_rewards": "Tagesbelohnungen",
    "panel.duels": "Panel-Duelle", "panel.lottery": "Tageslotterie", "panel.scratch_cards": "Rubbellose",
    "panel.savings": "Sparkonto", "panel.store_plus": "Erweiterter Zuschauer-Store",
    "currency.wallet": "Eigene Community-Währung", "currency.passive": "Passive Punktevergabe",
    "currency.follow": "Punkte für Follows", "currency.sub": "Punkte für Subs",
    "currency.bits": "Punkte für Bits", "currency.gift": "Punkte verschenken",
    "overlay.standard": "Standard-Overlays", "overlay.browser_sources": "Browserquellen",
    "alerts.live": "Live-Alerts", "channel_points.media": "Kanalpunkte-Medien",
    "panel.mod_basic": "Basis-Mod-Panel", "game.number_guess": "Zahlenraten",
    "tool.stopwatch": "Stempeluhr", "tool.raid_greeter": "Raid-Greeter",
    "panel.viewer_basic": "Basis-Zuschauer-Panel", "store.standard": "Standard-Store",
    "dbd.wishlist": "Dead-by-Daylight-Wunschliste",
    "overlay.social_rotator": "Social Media Rotator",
    "overlay.digital_printer": "Digital Printer",
    "overlay.ultimate_level_card": "Ultimate Level Card",
    "twitch.temporary_vips": "Temporäre VIPs",
    "twitch.credits_design": "Credits-Design",
    "twitch.custom_counters": "Eigene Counter",
    "twitch.watchtime": "Watchtime",
    "twitch.subathon": "Subathon",
    "twitch.stream24": "24-Stunden-Stream",
    "chat.wishlist": "Wunschlisten",
    "chat.tournament": "Turnier",
    "chat.viewer_games": "Spielen mit Zuschauern",
    "chat.snowball_royale": "Snowball Royale",
    "chat.bingo": "Bingo",
    "chat.duck_race": "Duck Race",
    "chat.kill_challenge": "Kill Challenge",
}


def feature_db_key(feature):
    """Encode a logical feature ID as a Firebase-safe child key.

    Realtime Database forbids '.', '#', '    "arena": ["game.arena"], "mining": ["game.mining"], "hilo": ["game.hilo"],
    "slot": ["game.slot"], "megaslot": ["game.megaslot"], "fishing": ["game.fishing"],
    "farming": ["game.farming"], "race": ["game.race"],
    "steal": ["heist.pickpocket"], "raffel": ["legacy.raffel"],
    "gambel": ["legacy.gambel"], "raffle": ["legacy.raffle"],
}
FEATURE_GAMES = {feature: game for game, features in GAME_FEATURES.items() for feature in features}
GAME_FEATURES_ALL = ["game.arena", "game.mining", "game.hilo", "game.slot", "game.megaslot", "game.fishing", "game.farming", "game.race"]
HEIST_FEATURES = ["heist.bank", "heist.train", "heist.treasure", "heist.casino", "heist.jail", "heist.breakout", "heist.gangs", "heist.safecracker", "heist.pickpocket"]
PROGRESSION_FEATURES = ["progress.daily_quests", "progress.weekly_quests", "progress.achievements", "progress.pets", "progress.album", "progress.levels", "progress.daily_rewards"]
PANEL_PLUS_FEATURES = ["panel.duels", "panel.lottery", "panel.scratch_cards", "panel.savings", "panel.store_plus"]
DURATION_OPTIONS = ((1, "1 Monat"), (3, "3 Monate"), (6, "6 Monate"), (12, "12 Monate"), (0, "Lifetime"))
LICENSE_DURATION_OPTIONS = ((-7, "7 Tage"), (1, "1 Monat"), (3, "3 Monate"), (6, "6 Monate"), (12, "1 Jahr"), (0, "Lifetime"))


def _license_duration_prices(lifetime_price):
    """Leitet feste Lizenzpreise anteilig aus dem Lifetime-Grundpreis ab."""
    base = Decimal(str(lifetime_price)).quantize(Decimal("0.01"))
    factors = {"7d": "0.10", "1": "0.20", "3": "0.35", "6": "0.55", "12": "0.80"}
    prices = {key: str((base * Decimal(factor)).quantize(Decimal("0.01"), rounding="ROUND_DOWN"))
              for key, factor in factors.items()}
    prices["lifetime"] = str(base)
    return prices

PRODUCT_CATALOG = {
    "arena": {"name": "2D-Viewer-Arena", "desc": DESC["arena"], "kind": "game", "product_type": "single_game", "games": ["arena"], "features": GAME_FEATURES["arena"], "sort": 10},
    "mining": {"name": "Minen", "desc": DESC["mining"], "kind": "game", "product_type": "single_game", "games": ["mining"], "features": GAME_FEATURES["mining"], "sort": 20},
    "hilo": {"name": "Hi-Lo", "desc": DESC["hilo"], "kind": "game", "product_type": "single_game", "games": ["hilo"], "features": GAME_FEATURES["hilo"], "sort": 30},
    "slot": {"name": "Slot Machine", "desc": DESC["slot"], "kind": "game", "product_type": "single_game", "games": ["slot"], "features": GAME_FEATURES["slot"], "sort": 40},
    "megaslot": {"name": "Mega Slot", "desc": DESC["megaslot"], "kind": "game", "product_type": "single_game", "games": ["megaslot"], "features": GAME_FEATURES["megaslot"], "sort": 50},
    "fishing": {"name": "Angel Game", "desc": DESC["fishing"], "kind": "game", "product_type": "single_game", "games": ["fishing"], "features": GAME_FEATURES["fishing"], "sort": 60},
    "farming": {"name": "Farm Game", "desc": DESC["farming"], "kind": "game", "product_type": "single_game", "games": ["farming"], "features": GAME_FEATURES["farming"], "sort": 70},
    "race": {"name": "Sim Racing", "desc": DESC["race"], "kind": "game", "product_type": "single_game", "games": ["race"], "features": GAME_FEATURES["race"], "sort": 80},
    "pack_casino": {"name": "🎰 Casino-Paket", "desc": "Slot Machine, Mega Slot und Hi-Lo.", "kind": "pack", "product_type": "game_bundle", "games": ["slot", "megaslot", "hilo"], "features": ["game.slot", "game.megaslot", "game.hilo"], "sort": 110},
    "pack_abenteuer": {"name": "🌾 Abenteuer-Paket", "desc": "Minen, Angeln und Farm.", "kind": "pack", "product_type": "game_bundle", "games": ["mining", "fishing", "farming"], "features": ["game.mining", "game.fishing", "game.farming"], "sort": 120},
    "pack_action": {"name": "⚔️ Action & Competition", "desc": "2D-Viewer-Arena und Sim Racing.", "kind": "pack", "product_type": "game_bundle", "games": ["arena", "race"], "features": ["game.arena", "game.race"], "sort": 130},
    "bundle_heist": {"name": "🏦 Heist & Gefängnis", "desc": "Crime- und Community-Spiele inklusive Bank Heist, Zug-Überfall, Schatzkarte, Gefängnis, Ausbruch, Banden, Safe-Knacker und Taschenraub.", "kind": "pack", "product_type": "community_bundle", "games": ["steal"], "features": HEIST_FEATURES, "sort": 210},
    "bundle_progression": {"name": "🏆 Community Progression", "desc": "Quests, Erfolge, Haustiere, Sammelalbum und dauerhafter Zuschauerfortschritt.", "kind": "pack", "product_type": "community_bundle", "games": [], "features": PROGRESSION_FEATURES, "sort": 220},
    "premium_viewer_panel": {"name": "🌐 Zuschauer-Panel Plus", "desc": "Premium-Erweiterungen für das kostenlose Zuschauer-Panel: Duelle, Lotterie, Rubbellose und Sparkonto.", "kind": "pack", "product_type": "premium", "games": [], "features": PANEL_PLUS_FEATURES, "sort": 230},
    "license_silver": {"name": "🥈 StreamDex SILBER", "desc": "Lizenz mit wählbarer Laufzeit und Community-Währung, Standard-Overlays, Browserquellen, Live-Alerts, Kanalpunkte-Medien, Basis-Mod-Panel, Zahlenraten, Social Media Rotator, Digital Printer, Credits-Design, eigenen Countern, Watchtime und Raffle.", "kind": "pack", "product_type": "platform_license", "games": [], "features": ["currency.wallet", "currency.passive", "currency.follow", "currency.sub", "currency.bits", "currency.gift", "overlay.standard", "overlay.browser_sources", "alerts.live", "channel_points.media", "panel.mod_basic", "game.number_guess", "overlay.social_rotator", "overlay.digital_printer", "twitch.credits_design", "twitch.custom_counters", "twitch.watchtime", "legacy.raffle"], "sort": 240, "price": 29.99, "duration_prices": _license_duration_prices(29.99)},
    "license_gold": {"name": "🥇 StreamDex GOLD", "desc": "Alles aus SILBER plus Stempeluhr, Raid-Greeter, Zuschauer-Panel, Store, DBD-Wunschliste, Ultimate Level Card, temporäre VIPs, Subathon, 24-Stunden-Stream sowie Heist & Gefängnis, Wunschlisten, Turnier, Spielen mit Zuschauern, Snowball Royale, Bingo, Duck Race und Kill Challenge.", "kind": "pack", "product_type": "platform_license", "games": [], "features": ["currency.wallet", "currency.passive", "currency.follow", "currency.sub", "currency.bits", "currency.gift", "overlay.standard", "overlay.browser_sources", "alerts.live", "channel_points.media", "panel.mod_basic", "game.number_guess", "overlay.social_rotator", "overlay.digital_printer", "twitch.credits_design", "twitch.custom_counters", "twitch.watchtime", "legacy.raffle", "tool.stopwatch", "tool.raid_greeter", "panel.viewer_basic", "store.standard", "dbd.wishlist", "overlay.ultimate_level_card", "twitch.temporary_vips", "twitch.subathon", "twitch.stream24", "heist.bank", "heist.train", "heist.treasure", "heist.casino", "heist.jail", "heist.breakout", "heist.gangs", "heist.safecracker", "heist.pickpocket", "chat.wishlist", "chat.tournament", "chat.viewer_games", "chat.snowball_royale", "chat.bingo", "chat.duck_race", "chat.kill_challenge"], "sort": 250, "price": 59.99, "duration_prices": _license_duration_prices(59.99)},
    "bundle_ultimate": {"name": "👑 StreamDex Ultimate", "desc": "Alle kostenpflichtigen Games und Community-Systeme.", "kind": "pack", "product_type": "ultimate", "games": ["arena", "mining", "hilo", "slot", "megaslot", "fishing", "farming", "race", "steal"], "features": GAME_FEATURES_ALL + HEIST_FEATURES + PROGRESSION_FEATURES + PANEL_PLUS_FEATURES, "sort": 300},
}


def default_items(games):
    """Create the v6 catalogue. Offers remain disabled until the admin sets term prices."""
    items = {}
    for item_id, spec in PRODUCT_CATALOG.items():
        product_games = [key for key in spec.get("games", []) if key in games]
        if spec["kind"] == "game" and not product_games:
            continue
        items[item_id] = {
            "kind": spec["kind"], "product_type": spec["product_type"],
            "name": spec["name"], "desc": spec["desc"], "price": float(spec.get("price", 0.50)),
            "games": product_games, "features": list(spec["features"]),
            "active": False, "sort": spec["sort"], "download_url": "",
            "duration_prices": dict(spec.get("duration_prices", {})),
            "pricing_required": not bool(spec.get("duration_prices")),
        }
    return items


def _item_access_keys(item):
    if not isinstance(item, dict):
        return set()
    features = item.get("features")
    if isinstance(features, list) and features:
        return {str(key) for key in features if str(key) in FEATURE_LABELS}
    return {feature for game in item.get("games", []) for feature in GAME_FEATURES.get(str(game), [])}


def _legacy_order_license_tier(order):
    """Recognize old platform-license orders whose only product field is item_name.

    The legacy dashboard order list used rows like "🥈 StreamDex SILBER" and
    "🥇 StreamDex GOLD". The buyer field "name" is intentionally not inspected:
    it contains the Twitch username, not the purchased product.
    """
    if not isinstance(order, dict):
        return None

    values = []
    for key in ("item_name", "product_name", "product_id", "product", "item", "sku"):
        value = order.get(key)
        if isinstance(value, (str, int)):
            values.append(str(value))

    raw_items = order.get("items")
    if isinstance(raw_items, list):
        for value in raw_items:
            if isinstance(value, dict):
                for key in ("product_id", "id", "name", "item_name", "sku"):
                    item_value = value.get(key)
                    if isinstance(item_value, (str, int)):
                        values.append(str(item_value))
            elif isinstance(value, (str, int)):
                values.append(str(value))

    normalized = [
        re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        for value in values
    ]
    text = " | ".join(normalized)

    gold = (
        "license gold" in text
        or "streamdex gold" in text
        or "gold license" in text
        or any(value == "gold" for value in normalized)
    )
    if gold:
        return "GOLD"

    silver = (
        "license silver" in text
        or "license silber" in text
        or "streamdex silver" in text
        or "streamdex silber" in text
        or "silver license" in text
        or "silber lizenz" in text
        or any(value in {"silver", "silber"} for value in normalized)
    )
    return "SILBER" if silver else None


def _order_access_features(order):
    raw = order.get("features")
    resolved = {str(key) for key in raw if str(key) in FEATURE_LABELS} if isinstance(raw, list) else set()
    if not resolved:
        resolved = {feature for game in order.get("games", []) for feature in GAME_FEATURES.get(str(game), [])}
    if not resolved:
        for product_id in order.get("items", []) if isinstance(order.get("items"), list) else []:
            if isinstance(product_id, dict):
                product_id = product_id.get("product_id") or product_id.get("id") or product_id.get("sku")
            resolved.update(PRODUCT_CATALOG.get(str(product_id), {}).get("features", []))

    # Old paid platform orders often contain only item_name, price, status and ts.
    # Restore the complete package rather than treating those orders as empty.
    legacy_tier = _legacy_order_license_tier(order)
    if legacy_tier == "SILBER":
        resolved.update(SILVER_FEATURES)
    elif legacy_tier == "GOLD":
        resolved.update(GOLD_FEATURES)
    return resolved


def _license_grant_duration_label(grant):
    """Readable duration stored in an order's immutable license grant."""
    if not isinstance(grant, dict):
        return "Nicht hinterlegt"
    try:
        days = int(grant.get("duration_days") or 0)
        months = int(grant.get("duration_months") or 0)
    except (TypeError, ValueError):
        return "Ungültige Laufzeit"
    if days == 7 and months == 0:
        return "7 Tage"
    if days == 0 and months == 0:
        return "Lifetime"
    if days == 0 and months == 1:
        return "1 Monat"
    if days == 0 and months == 3:
        return "3 Monate"
    if days == 0 and months == 6:
        return "6 Monate"
    if days == 0 and months == 12:
        return "1 Jahr"
    return "Ungültige Laufzeit"


def _order_duration_label(order):
    """Combine the stored durations for all products in an order without guessing."""
    if not isinstance(order, dict):
        return "Nicht hinterlegt"
    grants = order.get("licenses")
    if isinstance(grants, list) and grants:
        labels = [_license_grant_duration_label(grant) for grant in grants]
        return " + ".join(labels)
    # Legacy records may have explicit top-level duration fields.
    if "duration_days" in order or "duration_months" in order:
        return _license_grant_duration_label({
            "duration_days": order.get("duration_days", 0),
            "duration_months": order.get("duration_months", 0),
        })
    # Never infer Lifetime only because an old row omitted its duration.
    return "Laufzeit nicht gespeichert"


def _add_calendar_months_ms(timestamp_ms, months):
    dt = datetime.fromtimestamp(int(timestamp_ms) / 1000, tz=timezone.utc)
    index = dt.month - 1 + int(months)
    year, month = dt.year + index // 12, index % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return int(dt.replace(year=year, month=month, day=day).timestamp() * 1000)


def active_features(tid, now_ms=None, include_free_week=True):
    """Return active paid rights plus currently active admin Free Week rights."""
    if not tid:
        return set()
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    records = feature_entitlement_records(tid)
    active = set()
    if isinstance(records, dict):
        for feature, record in records.items():
            if record.get("active") is False:
                continue
            if record.get("license_type") == "lifetime":
                active.add(feature)
                continue
            try:
                expiry = int(record.get("expires_at_ms") or 0)
            except (TypeError, ValueError):
                expiry = 0
            if expiry > now_ms:
                active.add(feature)
    if include_free_week:
        free = db.reference("shop/free_week").get() or {}
        if isinstance(free, dict) and free.get("enabled") is True:
            try:
                start, end = int(free.get("starts_at_ms") or 0), int(free.get("ends_at_ms") or 0)
            except (TypeError, ValueError):
                start, end = 0, 0
            if start <= now_ms < end and end > start:
                # A temporary package trial grants features, never a purchased entitlement.
                free_tier = str(free.get("license_tier") or "").upper()
                if free_tier == "SILBER":
                    active.update(SILVER_FEATURES)
                elif free_tier == "GOLD":
                    active.update(GOLD_FEATURES)
                active.update(str(k) for k in free.get("features", []) if str(k) in FEATURE_LABELS)
                for game in free.get("games", []) if isinstance(free.get("games"), list) else []:
                    active.update(GAME_FEATURES.get(str(game), []))
                for product in free.get("products", []) if isinstance(free.get("products"), list) else []:
                    active.update(PRODUCT_CATALOG.get(str(product), {}).get("features", []))
    return active


def _normalize_order_grant_duration(grant, force_lifetime=False):
    """Accept the stored 7-day, month and Lifetime formats used by shop versions."""
    if force_lifetime:
        return 0, 0

    def parse(value, unit):
        if value is None or value == "":
            return 0, 0
        text = str(value).strip().casefold()
        compact = re.sub(r"[^a-z0-9]+", "", text)
        if compact in {"7tage", "7tag", "7days", "7day", "7d"}:
            return 0, 7
        if compact in {"lifetime", "lebenslang", "unbegrenzt", "dauerhaft"}:
            return 0, 0
        month_labels = {
            "1monat": 1, "1monate": 1, "1month": 1,
            "3monate": 3, "3months": 3,
            "6monate": 6, "6months": 6,
            "12monate": 12, "12months": 12,
            "1jahr": 12, "1year": 12,
        }
        if compact in month_labels:
            return month_labels[compact], 0
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"Ungültiger Laufzeitwert ({unit}).")
        if number == -7 or (number == 7 and unit == "Monate"):
            # -7 is the current shop sentinel; some older voucher orders stored
            # the same seven-day term as a positive 7 in duration_months.
            return 0, 7
        if unit in {"days", "Tage"}:
            return 0, number
        return number, 0

    raw_months = grant.get("duration_months", 0)
    raw_days = grant.get("duration_days", 0)
    months_from_field, days_from_months = parse(raw_months, "Monate")
    months_from_days, days_from_field = parse(raw_days, "Tage")
    months = months_from_field + months_from_days
    days = days_from_months + days_from_field

    # Manche ältere Gutscheinbestellungen speicherten die Laufzeit als Text.
    text_term = (
        grant.get("duration") or grant.get("duration_label")
        or grant.get("term") or grant.get("laufzeit") or ""
    )
    if text_term:
        text_months, text_days = parse(text_term, "Laufzeit")
        if text_days:
            days = text_days
            months = 0
        elif text_months:
            months = text_months
            days = 0
        elif str(text_term).strip().casefold() in {"lifetime", "lebenslang", "unbegrenzt", "dauerhaft"}:
            months = days = 0

    if days not in {0, 7} or (days and months != 0) or months not in {0, 1, 3, 6, 12}:
        raise ValueError("Erlaubte Laufzeiten sind 7 Tage, 1, 3, 6 oder 12 Monate sowie Lifetime.")
    return months, days


def _apply_order_license(order, order_code, force_lifetime=False):
    """Persist a license snapshot and aggregate per-feature active entitlements.

    A paid order is fulfilled by its paid status and recorded grant, never by its
    price. This also applies to 100%-coupon orders with a final amount of 0.00 EUR.
    """
    tid = str(order.get("tid") or "").strip()
    code = str(order_code or "").strip().upper()
    if not tid or not code or "/" in tid or "/" in code:
        raise ValueError("Für diese Bestellung fehlt eine gültige Konto- oder Bestellkennung.")
    grants = order.get("licenses") if isinstance(order.get("licenses"), list) else []
    if not grants:
        grants = [{
            "product_id": "legacy",
            "features": sorted(_order_access_features(order)),
            "games": list(order.get("games", [])) if isinstance(order.get("games"), list) else [],
            "duration_months": 0 if force_lifetime else order.get("duration_months", 0),
            "duration_days": 0 if force_lifetime else order.get("duration_days", 0),
        }]
    normalized = []
    for index, grant in enumerate(grants):
        if not isinstance(grant, dict):
            continue
        features = {str(k) for k in grant.get("features", []) if str(k) in FEATURE_LABELS}
        if not features:
            continue
        months, days = _normalize_order_grant_duration(grant, force_lifetime=force_lifetime)
        normalized.append({"product_id": str(grant.get("product_id") or index), "features": sorted(features),
                           "games": [str(g) for g in grant.get("games", []) if str(g) in GAME_FEATURES],
                           "duration_months": months, "duration_days": days})
    if not normalized:
        return set()
    license_ref = db.reference(f"shop/licenses/{tid}/{code}")
    payload = {"order_id": code, "name": str(order.get("name") or ""),
               "grants": normalized, "created_at_ms": int(time.time() * 1000)}

    # The paid shop order is the source of truth. Refresh the snapshot's grant
    # shape on repair instead of reusing a stale/partially written old snapshot.
    def save_snapshot(current):
        current = dict(current) if isinstance(current, dict) else {}
        current.update(order_id=code, name=payload["name"], grants=normalized)
        current.setdefault("created_at_ms", payload["created_at_ms"])
        return current

    license_ref.transaction(save_snapshot)
    saved = license_ref.get() or payload
    result = set()
    for index, grant in enumerate(normalized):
        months = int(grant.get("duration_months") or 0)
        days = int(grant.get("duration_days") or 0)
        source_id = f"{code}:{grant.get('product_id') or index}"
        created = int(saved.get("created_at_ms") or time.time() * 1000)
        for feature in {str(k) for k in grant.get("features", []) if str(k) in FEATURE_LABELS}:
            result.add(feature)
            safe_feature_key = feature_db_key(feature)
            ref = db.reference(f"shop/entitlements/{tid}/{safe_feature_key}")
            def merge(current, months=months, days=days, source_id=source_id, created=created):
                current = dict(current) if isinstance(current, dict) else {}
                sources = current.get("source_orders")
                sources = dict(sources) if isinstance(sources, dict) else {}
                if sources.get(source_id):
                    return current
                now = int(time.time() * 1000)
                if current.get("license_type") == "lifetime" or (months == 0 and days == 0):
                    current.update(active=True, license_type="lifetime",
                                   starts_at_ms=min(int(current.get("starts_at_ms") or created), created),
                                   expires_at_ms=None)
                else:
                    try:
                        old_expiry = int(current.get("expires_at_ms") or 0)
                    except (TypeError, ValueError):
                        old_expiry = 0
                    start = max(now, old_expiry)
                    expiry = start + days * 24 * 60 * 60 * 1000 if days else _add_calendar_months_ms(start, months)
                    current.update(active=True, license_type="term", starts_at_ms=int(current.get("starts_at_ms") or start),
                                   expires_at_ms=expiry)
                sources[source_id] = True
                current["source_orders"] = sources
                current["updated_at_ms"] = now
                return current
            ref.transaction(merge)
            # Mirror the effective feature record below the existing per-streamer
            # flags node as a fallback for app deployments with narrower Firebase rules.
            mirror_record = ref.get() or {}
            db.reference(f"game_flags/streamers/{tid}/_features/{safe_feature_key}").set(mirror_record)
    # Lifetime records are mirrored for compatibility with pre-v6 app builds only.
    for grant in normalized:
        if int(grant.get("duration_months") or 0) == 0 and int(grant.get("duration_days") or 0) == 0:
            for game in grant.get("games", []):
                db.reference(f"game_flags/streamers/{tid}/{game}").set(True)
            for feature in grant.get("features", []):
                game = FEATURE_GAMES.get(feature)
                if game:
                    db.reference(f"game_flags/streamers/{tid}/{game}").set(True)
    _sync_tour_skip_license_access(tid)
    return result


def migrate_legacy_paid_orders(tid):
    """Import historical paid purchases as Lifetime, remove Beta/manual unlocks, and keep only Lifetime legacy flags."""
    tid = str(tid or "").strip()
    if not tid:
        return 0
    # v6.1 deliberately uses a fresh marker: v6 may already have marked this
    # account complete before legacy item_name-only license orders were understood.
    marker = db.reference(f"shop/migrations/v6_1/legacy_orders/{tid}")
    if marker.get():
        return 0

    orders = db.reference("shop/orders").get() or {}
    imported = 0
    if isinstance(orders, dict):
        for order_id, order in orders.items():
            if not isinstance(order, dict) or order.get("status") != "paid" or str(order.get("tid") or "") != tid:
                continue
            if order.get("item") == "tourskip":
                continue
            if isinstance(order.get("licenses"), list):
                # v6 purchase: repair a partially completed fulfilment if necessary.
                _apply_order_license(order, str(order_id))
                continue
            if not _order_access_features(order):
                continue
            _apply_order_license(order, str(order_id), force_lifetime=True)
            imported += 1

    entitlements = feature_entitlement_records(tid)
    lifetime_features = {
        str(feature) for feature, record in entitlements.items()
        if isinstance(record, dict) and record.get("license_type") == "lifetime"
        and record.get("active") is not False
    }
    lifetime_games = {
        FEATURE_GAMES[feature] for feature in lifetime_features if feature in FEATURE_GAMES
    }
    flags_ref = db.reference(f"game_flags/streamers/{tid}")
    old_flags = flags_ref.get() or {}
    if isinstance(old_flags, dict):
        for game in GAME_FEATURES:
            if game in lifetime_games:
                flags_ref.child(game).set(True)
            else:
                flags_ref.child(game).delete()

    # A Beta invitation is not a purchase and must not survive the v6 migration.
    db.reference(f"shop/beta/{tid}").delete()
    marker.set({
        "completed_at_ms": int(time.time() * 1000),
        "imported_orders": imported,
        "lifetime_features": sorted(lifetime_features),
    })
    return imported

def migrate_all_legacy_paid_orders():
    """One-time v6 migration for every account with an existing paid order."""
    # Re-run the compatibility scan once after the legacy item_name resolver was
    # introduced. The old v6 marker must not suppress this repair pass.
    marker = db.reference("shop/migrations/v6_1/global_complete")
    if marker.get():
        return 0
    orders = db.reference("shop/orders").get() or {}
    accounts = {
        str(order.get("tid") or "").strip()
        for order in orders.values()
        if isinstance(order, dict) and order.get("status") == "paid"
        and order.get("item") != "tourskip" and str(order.get("tid") or "").strip()
    } if isinstance(orders, dict) else set()
    # Beta-only users also need the v6 cleanup even when they never bought anything.
    beta_records = db.reference("shop/beta").get() or {}
    if isinstance(beta_records, dict):
        accounts.update(str(tid).strip() for tid in beta_records if str(tid).strip())
    # Also clean per-streamer legacy switches that were set manually and are not tied to a beta record.
    old_streamer_flags = db.reference("game_flags/streamers").get() or {}
    if isinstance(old_streamer_flags, dict):
        accounts.update(str(tid).strip() for tid in old_streamer_flags if str(tid).strip())
    imported = 0
    for tid in sorted(accounts):
        imported += migrate_legacy_paid_orders(tid)
    marker.set({
        "completed_at_ms": int(time.time() * 1000),
        "accounts_checked": len(accounts),
        "orders_imported": imported,
    })
    return imported


def owned_features(tid):
    migrate_legacy_paid_orders(tid)
    _sync_tour_skip_license_access(tid)
    return active_features(tid)


def sync_paid_order_entitlements(tid):
    """Repair and mirror every paid order for exactly one Twitch account.

    This is deliberately independent of the one-time legacy migration marker:
    an admin can safely rerun it when an earlier licence write was incomplete.
    The immutable order/grant snapshot remains the source of truth.
    """
    tid = str(tid or "").strip()
    if not tid or not tid.isdigit():
        raise ValueError("Für die Lizenzübertragung wird eine gültige Twitch-ID benötigt.")

    orders = db.reference("shop/orders").get() or {}
    matched = synced = 0
    errors = []
    if isinstance(orders, dict):
        for order_id, order in orders.items():
            if (not isinstance(order, dict)
                    or str(order.get("status") or "").strip().lower() != "paid"
                    or str(order.get("tid") or "").strip() != tid
                    or order.get("item") == "tourskip"):
                continue
            matched += 1
            try:
                grants = order.get("licenses")
                if isinstance(grants, list) and grants:
                    # Current orders carry the exact selected term (including 7 days).
                    _apply_order_license(order, str(order_id))
                else:
                    # Legacy records may only carry item_name/features. Respect an
                    # explicit stored term; only truly undated legacy purchases use
                    # the historical lifetime migration rule.
                    if not _order_access_features(order):
                        continue
                    has_duration = "duration_days" in order or "duration_months" in order
                    _apply_order_license(order, str(order_id), force_lifetime=not has_duration)
                synced += 1
            except Exception as exc:
                detail = str(exc)[:160] if isinstance(exc, ValueError) else type(exc).__name__
                errors.append(f"{str(order_id)[:80]}: {detail}")

    # Ensure derived SILBER/GOLD side-rights are consistent after the repair.
    try:
        _sync_tour_skip_license_access(tid)
    except Exception as exc:
        errors.append(f"tour_skip: {type(exc).__name__}")

    return {"matched_orders": matched, "synced_orders": synced, "errors": errors}


# Zentrale Paket-Rechte: GOLD enthält alle SILBER-Rechte plus die exklusiven GOLD-Funktionen.
SILVER_FEATURES = frozenset(PRODUCT_CATALOG["license_silver"]["features"])
GOLD_FEATURES = frozenset(PRODUCT_CATALOG["license_gold"]["features"])
GOLD_ONLY_FEATURES = GOLD_FEATURES - SILVER_FEATURES


def license_tier(features):
    """Ermittelt FREE, SILBER oder GOLD ausschließlich anhand aktiver Lizenzrechte."""
    granted = set(features or ())
    if GOLD_FEATURES.issubset(granted):
        return "GOLD"
    if SILVER_FEATURES.issubset(granted):
        return "SILBER"
    return "FREE"


def feature_required_tier(feature):
    """Liefert die kleinste Lizenzstufe für ein Paket-Feature; None = kein Paket-Feature."""
    if feature in GOLD_ONLY_FEATURES:
        return "GOLD"
    if feature in SILVER_FEATURES:
        return "SILBER"
    return None


def _sync_tour_skip_license_access(tid):
    """SILBER/GOLD include the tour skip while paid rights are active; Free Week does not."""
    tid = str(tid or "").strip()
    if not tid or "/" in tid:
        return False

    paid_features = active_features(tid, include_free_week=False)
    tier = license_tier(paid_features)
    ref = db.reference(f"tour_skip/{tid}")
    current = ref.get()

    # A separately paid 2-Euro skip is permanent and must never be overwritten.
    if isinstance(current, dict) and current.get("source") == "payment":
        return True

    if tier in {"SILBER", "GOLD"}:
        required = GOLD_FEATURES if tier == "GOLD" else SILVER_FEATURES
        records = feature_entitlement_records(tid)
        expiries = []
        for feature in required:
            record = records.get(feature) if isinstance(records, dict) else None
            if isinstance(record, dict) and record.get("license_type") != "lifetime":
                try:
                    expiry = int(record.get("expires_at_ms") or 0)
                except (TypeError, ValueError):
                    expiry = 0
                if expiry:
                    expiries.append(expiry)
        expires_at_ms = min(expiries) if expiries else None
        if (not isinstance(current, dict) or current.get("source") != "license"
                or current.get("tier") != tier or current.get("expires_at_ms") != expires_at_ms):
            ref.set({
                "source": "license",
                "tier": tier,
                "expires_at_ms": expires_at_ms,
                "updated_at_ms": int(time.time() * 1000),
            })
        return True

    if isinstance(current, dict) and current.get("source") == "license":
        ref.delete()
    return False


def feature_is_unlocked(features, feature):
    return str(feature) in set(features or ())


def duration_price(item, months):
    prices = item.get("duration_prices") if isinstance(item.get("duration_prices"), dict) else {}
    months = int(months)
    key = "7d" if months == -7 else ("lifetime" if months == 0 else str(months))
    value = prices.get(key)
    if value in (None, ""):
        if item.get("pricing_required"):
            return None
        value = item.get("price")
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
        return amount if amount >= Decimal("0.50") else None
    except Exception:
        return None


def ensure_catalog_items(games):
    """Add v6 products without replacing the whole catalogue or clobbering concurrent admin edits."""
    root = db.reference("shop/items")
    stored = root.get() or {}
    stored = dict(stored) if isinstance(stored, dict) else {}
    for item_id, fresh in default_items(games).items():
        current = stored.get(item_id)
        if not isinstance(current, dict):
            root.child(item_id).set(fresh)
            stored[item_id] = fresh
            continue
        patch = {
            key: fresh[key]
            for key in ("kind", "product_type", "name", "desc", "games", "features", "sort")
        }
        if not isinstance(current.get("duration_prices"), dict):
            patch["duration_prices"] = {}
        if not (current.get("duration_prices") or {}):
            if fresh.get("product_type") == "platform_license":
                patch["duration_prices"] = dict(fresh.get("duration_prices", {}))
                patch["price"] = float(fresh.get("price", 0.50))
                patch["pricing_required"] = False
            else:
                patch["active"] = False
                patch["pricing_required"] = True
        if fresh.get("product_type") == "platform_license":
            current_prices = current.get("duration_prices")
            current_prices = dict(current_prices) if isinstance(current_prices, dict) else {}
            try:
                lifetime = Decimal(str(current_prices.get("lifetime") or fresh.get("price", 0.50)))
            except Exception:
                lifetime = Decimal(str(fresh.get("price", 0.50)))
            merged_prices = _license_duration_prices(lifetime)
            merged_prices.update(current_prices)
            merged_prices["lifetime"] = str(lifetime.quantize(Decimal("0.01")))
            if merged_prices != current_prices:
                patch["duration_prices"] = merged_prices
                patch["price"] = float(lifetime)
                patch["pricing_required"] = False
        root.child(item_id).update(patch)
        current = dict(current)
        current.update(patch)
        stored[item_id] = current
    for item_id, old in list(stored.items()):
        if item_id not in PRODUCT_CATALOG and isinstance(old, dict) and old.get("active", True):
            root.child(item_id).update({"active": False})
            old = dict(old)
            old["active"] = False
            stored[item_id] = old
    return stored


def _price(x):
    return str(Decimal(str(x)).quantize(Decimal("0.01")))


def _safe_download_url(value):
    """Accept only ordinary HTTPS download links; reject schemes like javascript: or file:."""
    url = str(value or "").strip()
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return url


def _order_downloads(code, tid, items):
    """Return downloadable game modules only for a paid order belonging to the current Twitch account."""
    code = str(code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", code):
        return None, []
    order = db.reference(f"shop/orders/{code}").get()
    if not isinstance(order, dict) or order.get("status") != "paid" or str(order.get("tid") or "") != str(tid):
        return None, []

    ordered_games = set(order.get("games", [])) if isinstance(order.get("games"), list) else set()
    links = []
    for game in sorted(ordered_games):
        product = next(
            (item for item in items.values()
             if item.get("kind", "game") == "game" and game in item.get("games", [])),
            None,
        )
        url = _safe_download_url(product.get("download_url")) if isinstance(product, dict) else ""
        if url:
            links.append({
                "game": game,
                "name": str(product.get("name") or game),
                "url": url,
            })
    return order, links


def _render_order_downloads(tid, items):
    """Order-code lookup for repeat downloads, scoped to the currently selected Twitch account."""
    expanded = bool(st.session_state.get("download_order_code"))
    with st.expander("📥 Gekaufte Game-Module herunterladen", expanded=expanded):
        st.caption("Du brauchst den Bestellcode und musst das zugehörige Twitch-Konto im Shop ausgewählt haben.")
        with st.form("shop_download_lookup"):
            candidate = st.text_input("Bestellcode", placeholder="z. B. SDX-ABC234", max_chars=10)
            submitted = st.form_submit_button("Downloads anzeigen")
        if submitted:
            order, _ = _order_downloads(candidate, tid, items)
            if order is None:
                st.error("Bestellung nicht gefunden, noch nicht bezahlt oder sie gehört zu einem anderen Twitch-Konto.")
            else:
                st.session_state["download_order_code"] = candidate.strip().upper()
                st.rerun()

        code = st.session_state.get("download_order_code")
        if code:
            order, links = _order_downloads(code, tid, items)
            if order is None:
                st.session_state.pop("download_order_code", None)
                st.warning("Der gespeicherte Download-Aufruf passt nicht zu diesem Konto. Gib deinen Bestellcode erneut ein.")
            elif not links:
                st.info("Die Bestellung ist bezahlt, aber für diese Games sind noch keine gültigen HTTPS-Download-Links hinterlegt. Bitte im Shop-Admin die Download-Links der einzelnen Games eintragen.")
            else:
                st.caption(f"Downloads für Bestellung **{code}** · {len(links)} Modul(e)")
                for link in links:
                    st.link_button(
                        f"⬇️ {link['name']} herunterladen",
                        link["url"],
                        use_container_width=True,
                    )


@st.cache_data(ttl=60, show_spinner=False)
def _presence():
    return db.reference("presence").get() or {}


def find_streamer(name):
    n = name.strip().lstrip("@").lower()
    for tid, p in _presence().items():
        if isinstance(p, dict) and str(p.get("twitch_username", "")).lower() == n:
            return tid, p
    return None, None


def load_items(active_only=True):
    items = db.reference("shop/items").get() or {}
    items = {k: v for k, v in items.items() if isinstance(v, dict) and (v.get("active", True) or not active_only)}
    return dict(sorted(items.items(), key=lambda kv: (kv[1].get("sort", 50), kv[1].get("name", ""))))


def shop_settings():
    return db.reference("shop/settings").get() or {}


def owned_games(tid, features=None):
    """Legacy game IDs derived only from purchase entitlements or an active Free Week."""
    granted = set(features) if features is not None else owned_features(tid)
    return {FEATURE_GAMES[feature] for feature in granted if feature in FEATURE_GAMES}


def _se():
    return {"Authorization": f"Bearer {st.secrets['streamelements']['jwt']}"}


def cart_view(cart, items, have, durations=None, have_features=None):
    """Drop products already wholly owned and overlapping products from the same cart."""
    durations = durations if isinstance(durations, dict) else {}
    have_features = set(have_features or ())
    ids = []
    for item_id in dict.fromkeys(cart):
        item = items.get(item_id)
        if not isinstance(item, dict):
            continue
        features = _item_access_keys(item)
        # Platform-Lizenzen bleiben kaufbar, auch wenn sie bereits aktiv sind:
        # der Streamer kann damit eine Laufzeit verlängern oder erneut erwerben.
        if features and features <= have_features and item.get("product_type") != "platform_license":
            continue
        ids.append(item_id)
    ids.sort(key=lambda item_id: -len(_item_access_keys(items[item_id])))
    kept, covered_features, covered_games = [], set(), set()
    for item_id in ids:
        item = items[item_id]
        features = _item_access_keys(item)
        if features and features <= covered_features:
            continue
        price = duration_price(item, int(durations.get(item_id, 0)))
        if price is None:
            continue
        kept.append(item_id)
        covered_features |= features
        covered_games |= set(item.get("games", []))
    total = sum(duration_price(items[item_id], int(durations.get(item_id, 0))) for item_id in kept)
    return kept, total, Decimal(0), covered_games

def validate_coupon(code):
    code = (code or "").strip().upper()
    c = db.reference(f"shop/coupons/{code}").get() if code and code.replace("-", "").replace("_", "").isalnum() else None
    if not isinstance(c, dict) or not c.get("active", True):
        return False, None, "Code ungültig."
    if c.get("expires") and str(c["expires"]) < date.today().isoformat():
        return False, None, "Dieser Code ist abgelaufen."
    if int(c.get("max_uses") or 0) and int(c.get("uses") or 0) >= int(c["max_uses"]):
        return False, None, "Dieser Code wurde schon zu oft benutzt."
    if c.get("type") == "amount" and float(c.get("balance") or 0) <= 0:
        return False, None, "Dieser Gutschein ist aufgebraucht."
    return True, dict(c, code=code), ""


def apply_coupon(total, c):
    """Prozent-Code: min. 0,50 € Restpreis. Wert-Gutschein: zieht Guthaben ab, darf bis 0 € gehen (dann kostenlos)."""
    if not c:
        return total, Decimal(0)
    if c.get("type") == "amount":
        d = min(Decimal(str(c.get("balance") or 0)).quantize(Decimal("0.01")), total)
        return total - d, d
    final = max(Decimal("0.50"), (total * (Decimal(100) - Decimal(str(c.get("percent", 0)))) / 100).quantize(Decimal("0.01")))
    return final, max(Decimal(0), total - final)


def release_credit(o):
    """Reserviertes Gutschein-Guthaben einer NICHT bezahlten Bestellung zurückbuchen."""
    if o.get("coupon_type") == "amount" and o.get("status") != "paid" and o.get("coupon"):
        d = float(o.get("discount") or 0)
        if d > 0:
            db.reference(f"shop/coupons/{o['coupon']}").transaction(
                lambda c: dict(c, balance=round(float(c.get("balance") or 0) + d, 2)) if c else c)


def cancel_order(code):
    o = db.reference(f"shop/orders/{code}").get()
    if isinstance(o, dict) and o.get("status") == "pending":
        release_credit(o)
        db.reference(f"shop/orders/{code}").delete()


def create_cart_order(tid, name, ids, items, coupon="", gift=None, durations=None):
    code = "SDX-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    durations = durations if isinstance(durations, dict) else {}
    games = sorted({g for i in ids for g in items[i].get("games", [])})
    licenses = []
    for item_id in ids:
        selected_duration = int(durations.get(item_id, 0))
        if selected_duration not in {-7, 0, 1, 3, 6, 12}:
            raise ValueError("Ungültige Laufzeit für ein Shop-Produkt.")
        price = duration_price(items[item_id], selected_duration)
        if price is None:
            raise ValueError(f"Für {items[item_id].get('name', item_id)} ist diese Laufzeit noch nicht konfiguriert.")
        licenses.append({
            "product_id": str(item_id),
            "features": sorted(_item_access_keys(items[item_id])),
            "games": list(items[item_id].get("games", [])),
            "duration_months": 0 if selected_duration == -7 else selected_duration,
            "duration_days": 7 if selected_duration == -7 else 0,
        })
    total = sum(duration_price(items[i], int(durations.get(i, 0))) for i in ids)
    ok, c, _ = validate_coupon(coupon) if coupon else (False, None, "")   # serverseitig neu geprüft
    final, disc = apply_coupon(total, c if ok else None)
    if ok and c.get("type") == "amount" and disc > 0:                      # Guthaben reservieren (atomar)
        def take(cur):
            if not cur or Decimal(str(cur.get("balance") or 0)) < disc:
                raise _Skip()
            return dict(cur, balance=round(float(Decimal(str(cur["balance"])) - disc), 2))
        try:
            db.reference(f"shop/coupons/{c['code']}").transaction(take)
        except _Skip:
            raise ValueError("Das Guthaben dieses Gutscheins reicht nicht mehr.")
    features = sorted({feature for grant in licenses for feature in grant["features"]})
    item_names = [
        f"{items[item_id]['name']} · {_license_grant_duration_label(grant)}"
        for item_id, grant in zip(ids, licenses)
    ]
    order = {"tid": tid, "name": name, "item": "cart", "item_name": " + ".join(item_names)[:200],
             "items": ids, "games": games, "features": features, "licenses": licenses,
             "price": _price(final), "gross": _price(total), "status": "pending", "ts": {".sv": "timestamp"}}
    if ok:
        order.update(coupon=c["code"], coupon_type=c.get("type", "percent"), partner=c.get("partner", ""), discount=_price(disc))
    if gift:
        order.update(gift_from=str(gift.get("from", ""))[:40], gift_msg=str(gift.get("msg", ""))[:100])
    db.reference(f"shop/orders/{code}").set(order)
    return code, _price(final)


def _find_tip(code, price):
    h = _se()
    api = "https://api.streamelements.com/kappa/v2"
    r = requests.get(f"{api}/channels/me", headers=h, timeout=15)
    r.raise_for_status()
    r = requests.get(f"{api}/tips/{r.json()['_id']}", params={"limit": 100}, headers=h, timeout=20)
    r.raise_for_status()
    cur = st.secrets["streamelements"].get("currency", "EUR").upper()
    for t in r.json().get("docs", []):
        d = t.get("donation") or {}
        if (code in str(d.get("message", "")).upper() and t.get("status", "success") == "success"
                and str(d.get("currency", "")).upper() == cur and Decimal(str(d.get("amount", 0))) >= Decimal(price)):
            return t
    return None


def fulfill(code, manual=False, payment_id=None):
    """Gibt (ok, Text) zurück. Ein Tip und eine Bestellung werden höchstens einmal verbucht."""
    order_code = str(code or "").strip().upper()
    ref = db.reference(f"shop/orders/{order_code}")
    order = ref.get()
    if not isinstance(order, dict):
        return False, "Unbekannter Bestellcode."
    if order.get("status") == "paid":
        try:
            _apply_order_license(order, order_code)
        except Exception as exc:
            print(f"[shop] Paid-order entitlement repair failed ({type(exc).__name__})")
            return False, "Die Zahlung ist bereits verbucht, aber die Lizenz konnte nicht vollständig aktualisiert werden. Bitte erneut prüfen oder den Support kontaktieren."
        return True, f"Bereits verbucht: **{order.get('item_name', order_code)}** für {order.get('name', '')}."
    tip_id = str(payment_id or "manuell") if manual else "manuell"
    if not manual:
        try:
            tip = _find_tip(order_code, order["price"])
        except Exception as e:
            return False, f"StreamElements-Abfrage fehlgeschlagen: {e}"
        if not tip:
            return False, "Noch keine passende Zahlung gefunden. Prüfe Betrag und Code in der Nachricht und versuche es in ein paar Sekunden erneut."
        tip_id = str(tip["_id"])

        def use(cur):
            if cur:
                # StreamElements-Tips können bereits unserem Bestellcode zugeordnet
                # sein, obwohl der vorherige Lauf vor dem Statuswechsel abgebrochen ist.
                # Dieselbe Bestellung darf dieselbe Tip-ID deshalb idempotent erneut nutzen;
                # eine andere Bestellung darf diese Zahlung weiterhin niemals übernehmen.
                existing_order = cur.get("order") if isinstance(cur, dict) else str(cur)
                if str(existing_order or "").upper() == order_code:
                    return cur
                raise _Skip()
            return order_code
        try:
            db.reference(f"shop/used_tips/{tip_id}").transaction(use)
        except _Skip:
            return False, "Diese Zahlung wurde schon einer anderen Bestellung zugeordnet."

    def claim(cur):
        if not cur or cur.get("status") != "pending":
            raise _Skip()
        return dict(cur, status="paid", tip_id=tip_id, paid_ts={".sv": "timestamp"})
    try:
        ref.transaction(claim)
    except _Skip:
        return False, "Die Bestellung wird gerade verarbeitet oder ist schon verbucht."
    if order.get("item") == "tourskip":
        db.reference(f"tour_skip/{order['tid']}").set({
            "order": order_code, "source": "payment", "ts": {".sv": "timestamp"}
        })
        return True, f"✅ Zahlung erhalten! Danke für deine Spende. Das Überspringen ist für **{order['name']}** freigeschaltet. Klicke in der App auf „Ich habe bezahlt – prüfen“."
    try:
        _apply_order_license(order, order_code)
    except Exception as exc:
        print(f"[shop] Entitlement write failed ({type(exc).__name__})")
        return False, "Zahlung erhalten, aber die Lizenz konnte nicht vollständig geschrieben werden. Bitte erneut prüfen oder den Support kontaktieren."
    if "gift_from" in order:
        try:
            db.reference(f"gifts/{order['tid']}/{order_code}").set({
                "from": order.get("gift_from", ""), "msg": order.get("gift_msg", ""),
                "items": order.get("item_name", ""), "ts": {".sv": "timestamp"},
            })
        except Exception:
            pass
    if order.get("coupon"):
        try:
            db.reference(f"shop/coupons/{order['coupon']}").transaction(
                lambda c: dict(c, uses=int(c.get("uses") or 0) + 1,
                               revenue=round(float(c.get("revenue") or 0) + float(order["price"]), 2)) if c else c
            )
        except Exception:
            pass
    return True, f"✅ Zahlung erhalten! **{order.get('item_name', order_code)}** ist für **{order.get('name', '')}** freigeschaltet (in der App nach ca. 1 Minute aktiv)."


CSS = """<style>
.block-container{max-width:1320px;padding-top:1.35rem;padding-bottom:3rem}
:root{--shop-purple:#8b5cf6;--shop-cyan:#22d3ee;--shop-line:rgba(148,163,184,.18);--shop-muted:#9aa8c7}
.sd-shop-hero{position:relative;overflow:hidden;border-radius:24px;padding:clamp(1.4rem,4vw,3rem);margin:0 0 1.4rem;color:#fff;
background:radial-gradient(ellipse at 88% 12%,rgba(34,211,238,.22),transparent 34%),radial-gradient(ellipse at 2% 100%,rgba(139,92,246,.26),transparent 40%),linear-gradient(125deg,#0e142b 0%,#161538 56%,#0d243b 100%);
border:1px solid rgba(167,139,250,.28);box-shadow:0 24px 60px rgba(3,7,18,.28),inset 0 1px 0 rgba(255,255,255,.06)}
.sd-shop-eyebrow{display:flex;align-items:center;gap:9px;font-size:.7rem;letter-spacing:.17em;text-transform:uppercase;font-weight:800;color:#c4b5fd}
.sd-shop-dot{width:8px;height:8px;background:#22d3ee;border-radius:50%;box-shadow:0 0 14px #22d3ee;display:inline-block}
.sd-shop-hero h1{font-size:clamp(2rem,4vw,3.25rem)!important;line-height:1.05!important;letter-spacing:-.055em!important;color:#fff!important;margin:.8rem 0 .7rem!important;padding:0!important}
.sd-shop-hero h1 span{background:linear-gradient(100deg,#c4b5fd,#67e8f9);-webkit-background-clip:text;background-clip:text;color:transparent}
.sd-shop-hero p{max-width:760px;color:#c2cce3;font-size:1rem;line-height:1.7;margin:0}
.sd-shop-hero-foot{display:flex;gap:8px;flex-wrap:wrap;margin-top:1.35rem}
.sd-shop-hero-foot span{padding:7px 11px;border-radius:999px;background:rgba(255,255,255,.055);border:1px solid rgba(203,213,225,.14);font-size:.76rem;color:#dbeafe;font-weight:700}
.sd-shop-section-title{display:flex;align-items:center;gap:10px;margin:.4rem 0 .25rem;font-size:1.12rem;font-weight:800;letter-spacing:-.02em}
.sd-shop-section-sub{color:var(--shop-muted);font-size:.86rem;margin:0 0 1rem}
.sd-shop-account{background:linear-gradient(135deg,rgba(20,28,52,.94),rgba(12,24,42,.92));border:1px solid var(--shop-line);border-radius:18px;padding:1rem 1.1rem;margin-bottom:1.15rem}
.sd-shop-account-tag{display:inline-flex;align-items:center;gap:7px;padding:5px 9px;border-radius:999px;background:rgba(34,197,94,.09);border:1px solid rgba(34,197,94,.23);color:#86efac;font-size:.72rem;font-weight:800}
.sd-shop-account-copy{color:#aab8d4;font-size:.82rem;line-height:1.55}
.sd-shop-step-row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:1.25rem 0}
.sd-shop-step{background:rgba(15,23,42,.62);border:1px solid var(--shop-line);border-radius:14px;padding:12px 13px}
.sd-shop-step b{display:block;font-size:.82rem;color:#edf2ff;margin-bottom:3px}
.sd-shop-step span{font-size:.74rem;line-height:1.45;color:#94a3c8}
.ct{font-size:1.14rem;font-weight:800;letter-spacing:-.02em;line-height:1.35;margin:.7rem 0 .3rem;color:#f4f5ff}
.cd{font-size:.84rem;line-height:1.6;color:#aab6d0;min-height:2.8em}
.sd-shop-card-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sd-shop-kind{display:inline-block;padding:4px 9px;border-radius:999px;font-size:.66rem;letter-spacing:.1em;font-weight:900;text-transform:uppercase;background:rgba(139,92,246,.15);border:1px solid rgba(167,139,250,.27);color:#c4b5fd}
.sd-shop-kind.pack{background:rgba(34,211,238,.09);border-color:rgba(34,211,238,.25);color:#67e8f9}
.sd-shop-state{font-size:.7rem;color:#86efac;font-weight:800}
.sd-shop-icon{display:flex;align-items:center;justify-content:center;width:52px;height:52px;border-radius:16px;margin:.9rem 0 .55rem;
font-size:1.65rem;background:radial-gradient(circle at 35% 20%,rgba(196,181,253,.22),transparent 60%),linear-gradient(135deg,rgba(139,92,246,.18),rgba(34,211,238,.07));border:1px solid rgba(167,139,250,.23)}
.price{font-size:1.72rem;line-height:1.3;font-weight:900;letter-spacing:-.04em;color:#c4b5fd;margin:.8rem 0 .45rem}
.price .unit{font-size:.77rem;font-weight:600;letter-spacing:0;color:#9aa8c7}
.old{text-decoration:line-through;opacity:.58;font-size:.86rem;margin-left:.45rem;font-weight:500;color:#b9c3d9;letter-spacing:0}
.badge{display:inline-flex;align-items:center;gap:4px;background:rgba(34,197,94,.12);border:1px solid rgba(34,197,94,.22);color:#86efac;border-radius:999px;padding:4px 9px;font-size:.7rem;font-weight:800}
.badge.save{background:rgba(245,179,1,.1);border-color:rgba(245,179,1,.24);color:#fcd34d}
.chips{display:flex;gap:5px;flex-wrap:wrap;margin:.55rem 0}
.chips span{display:inline-block;background:rgba(255,255,255,.045);border:1px solid rgba(148,163,184,.14);border-radius:7px;padding:4px 7px;font-size:.68rem;color:#c7d2e8}
.sd-shop-price-row{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap}
.sd-shop-filter-note{font-size:.75rem;color:#a6b5d2;margin:.15rem 0 .7rem}
.sd-shop-empty{border:1px dashed rgba(148,163,184,.28);background:rgba(15,23,42,.45);border-radius:15px;padding:1.1rem;color:#aab6d0;font-size:.86rem;line-height:1.6}
.sd-shop-cart-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:.7rem}
.sd-shop-cart-count{display:inline-flex;align-items:center;justify-content:center;min-width:25px;height:25px;padding:0 7px;border-radius:99px;background:rgba(139,92,246,.18);border:1px solid rgba(167,139,250,.25);color:#ddd6fe;font-weight:800;font-size:.72rem}
.sd-shop-cart-line{padding:9px 0;border-bottom:1px solid rgba(148,163,184,.13)}
.sd-shop-total-label{font-size:.76rem;color:#9aa8c7;text-transform:uppercase;letter-spacing:.08em;font-weight:800}
.sd-shop-total{font-size:1.8rem;font-weight:900;letter-spacing:-.045em;color:#d8b4fe;margin:.1rem 0 .35rem}
.sd-shop-checkout-note{font-size:.75rem;line-height:1.55;color:#9eacc8}
.sd-shop-checkout-step{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px solid rgba(148,163,184,.12)}
.sd-shop-checkout-step b{display:block;font-size:.82rem;color:#eef2ff}
.sd-shop-checkout-step span{font-size:.76rem;color:#a5b4cf;line-height:1.5}
.sd-shop-checkout-num{flex:0 0 27px;height:27px;border-radius:9px;display:flex;align-items:center;justify-content:center;background:rgba(139,92,246,.16);border:1px solid rgba(167,139,250,.2);color:#ddd6fe;font-weight:900;font-size:.75rem}
.banner{background:linear-gradient(110deg,rgba(120,53,15,.24),rgba(245,158,11,.08));border:1px solid rgba(245,179,1,.3);color:#fde68a;border-radius:13px;padding:.8rem 1rem;margin:0 0 1.1rem}
div[data-testid="stVerticalBlockBorderWrapper"]{border-radius:17px}
.stButton>button,.stLinkButton>a,.stFormSubmitButton>button{border-radius:11px;font-weight:800}
.stButton>button[kind="primary"],.stFormSubmitButton>button[kind="primary"]{box-shadow:0 6px 19px rgba(139,92,246,.18)}
div[data-testid="stExpander"] details{background:rgba(12,18,37,.74);border:1px solid var(--shop-line);border-radius:13px}
.sd-shop-legal{font-size:.8rem;color:#9aa8c7;margin-top:.5rem}
@media(max-width:760px){.sd-shop-step-row{grid-template-columns:1fr}.sd-shop-hero{border-radius:18px}.sd-shop-account{padding:.8rem}.ct{font-size:1.02rem}}
</style>"""


def _add(i, months=0):
    cart = st.session_state.setdefault("cart", [])
    if i not in cart:
        cart.append(i)
    st.session_state.setdefault("cart_durations", {})[i] = int(months)


def _rm(i):
    st.session_state["cart"] = [x for x in st.session_state.get("cart", []) if x != i]
    st.session_state.setdefault("cart_durations", {}).pop(i, None)


def _card(iid, it, items, have, cart, have_features=None):
    games = it.get("games", [])
    features = _item_access_keys(it)
    have_features = set(have_features or ())
    pack = it.get("kind") == "pack"
    is_platform_license = it.get("product_type") == "platform_license"
    license_active = bool(features) and features <= have_features and is_platform_license
    # Aktive SILBER-/GOLD-Lizenzen bleiben auswählbar, damit alle Laufzeiten
    # sichtbar sind und eine Verlängerung direkt in den Warenkorb gelegt werden kann.
    owned = bool(features) and features <= have_features and not is_platform_license
    duration_options = LICENSE_DURATION_OPTIONS if is_platform_license else DURATION_OPTIONS
    configured = [(months, label, duration_price(it, months)) for months, label in duration_options]
    configured = [(m, label, price) for m, label, price in configured if price is not None]
    choices = [months for months, _, _ in configured]
    labels = {months: label for months, label, _ in configured}

    # Die angezeigte Summe folgt immer der aktuell gewählten Laufzeit.
    # Im Warenkorb gilt die dort gespeicherte Laufzeit, sonst die Auswahl der Produktkarte.
    selected_months = None
    selected_price = None
    if configured and not owned:
        if iid in cart:
            try:
                candidate = int(st.session_state.get("cart_durations", {}).get(iid, choices[0]))
            except (TypeError, ValueError):
                candidate = choices[0]
        else:
            widget_key = f"shop_duration_{iid}"
            raw_candidate = st.session_state.get(widget_key, choices[0])
            try:
                candidate = int(raw_candidate)
            except (TypeError, ValueError):
                candidate = choices[0]
            if candidate not in choices:
                # Veraltete Widget-Auswahlen abfangen, wenn ein Admin Laufzeiten ändert.
                st.session_state.pop(widget_key, None)
                candidate = choices[0]
        selected_months = candidate if candidate in choices else choices[0]
        selected_price = duration_price(it, selected_months)

    with st.container(border=True):
        label_map = {
            game: item.get("name", game)
            for item in items.values() if item.get("kind", "game") == "game"
            for game in item.get("games", [])
        }
        chips = ""
        if pack:
            chip_names = [label_map.get(game, game) for game in games]
            if not chip_names:
                chip_names = [FEATURE_LABELS.get(feature, feature) for feature in sorted(features)]
            chips = '<div class="chips">' + "".join(
                f"<span>{html.escape(str(name))}</span>" for name in chip_names
            ) + "</div>"
        category = ("SILBER · LIZENZ" if iid == "license_silver" else "GOLD · LIZENZ") if it.get("product_type") == "platform_license" else ("PREMIUM" if it.get("product_type") in {"premium", "ultimate"} else ("COMMUNITY-PAKET" if it.get("product_type") == "community_bundle" else ("PACK" if pack else "EINZEL-GAME")))
        category_class = "sd-shop-kind pack" if pack else "sd-shop-kind"
        icon = "💎" if it.get("product_type") == "platform_license" else ("🎁" if pack else next((char for char in str(it.get("name", ""))[:4] if ord(char) > 255), "🎮"))
        title = html.escape(str(it.get("name") or iid))
        description = html.escape(str(it.get("desc") or ""))
        if owned:
            status = '<span class="sd-shop-state">✓ Vollständig freigeschaltet</span>'
        elif license_active:
            status = '<span class="sd-shop-state">✓ Aktiv · Laufzeit verlängerbar</span>'
        else:
            status = ""
        if owned:
            price_html = ""
        elif selected_price is not None:
            selected_label = html.escape(labels.get(selected_months, ""))
            price_html = (
                f'<div class="price">{selected_price:.2f} '
                f'<span class="unit">EUR · einmalig für {selected_label}</span></div>'
            )
        else:
            price_html = '<div class="price">Preis folgt</div>'
        st.markdown(
            f'<div class="sd-shop-card-top"><span class="{category_class}">{category}</span>{status}</div>'
            f'<div class="sd-shop-icon">{html.escape(icon)}</div>'
            f'<div class="ct">{title}</div><div class="cd">{description}</div>{chips}'
            f'<div class="sd-shop-price-row">{price_html}</div>',
            unsafe_allow_html=True,
        )
        if owned:
            st.caption("Alle Funktionen dieses Angebots sind für deinen Kanal bereits freigeschaltet.")
        elif not it.get("active", True) or not configured:
            st.caption("Dieses Angebot wird gerade vorbereitet und ist noch nicht kaufbar.")
        elif iid in cart:
            st.caption("Laufzeit im Warenkorb: " + labels.get(selected_months, "Lifetime"))
            st.button(
                "✓ Im Warenkorb · entfernen",
                key=f"rm_c_{iid}", on_click=_rm, args=(iid,),
                use_container_width=True,
            )
        else:
            st.selectbox(
                "Laufzeit",
                choices,
                format_func=lambda value: labels[value],
                key=f"shop_duration_{iid}",
            )
            st.button(
                "Zum Warenkorb  →",
                key=f"add_{iid}",
                on_click=_add,
                args=(iid, selected_months),
                type="primary",
                use_container_width=True,
            )


PAYPAL_RETURN_BASE = "https://streamdex.streamlit.app/"
TEBEX_API_BASE = "https://headless.tebex.io/api"


def _tebex_config():
    """Return Tebex Headless configuration. The account token identifies the public webstore."""
    try:
        settings = st.secrets["tebex"]
        account_token = str(settings.get("account_token", "") or "").strip()
        packages = settings.get("packages", {})
    except Exception:
        return None
    if not re.fullmatch(r"[A-Za-z0-9-]{8,120}", account_token):
        return None
    if not isinstance(packages, dict):
        packages = {}
    package_map = {
        str(key): str(value).strip()
        for key, value in packages.items()
        if str(key).strip() and re.fullmatch(r"[0-9]+", str(value).strip())
    }
    return {"account_token": account_token, "packages": package_map}


def _tebex_api_request(config, method, path, payload=None):
    """Call the public Tebex Headless API and return JSON, hiding transport details from customers."""
    url = f"{TEBEX_API_BASE}/{path.lstrip('/')}"
    try:
        response = requests.request(
            method.upper(),
            url,
            json=payload,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=15,
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Ungültige Antwort vom Tebex-Shop.")
        return result
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (400, 404, 422):
            raise ValueError(
                "Tebex hat den Warenkorb abgelehnt. Prüfe, ob alle Paket-IDs und ein verwendeter Gutschein im Tebex-Store existieren."
            ) from exc
        raise RuntimeError(
            "Der Tebex-Shop ist momentan nicht erreichbar. Bitte versuche es gleich erneut."
        ) from exc
    except (ValueError, TypeError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(("Tebex hat", "Ungültige Antwort")):
            raise
        raise RuntimeError("Tebex hat eine ungültige Antwort zurückgegeben.") from exc


def _tebex_response_data(response):
    data = response.get("data", response) if isinstance(response, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Tebex hat keine gültigen Warenkorbdaten zurückgegeben.")
    return data


def _tebex_return_url(route, username, order_code):
    query = {
        "shop": "1",
        route: "1",
        "u": str(username or "")[:100],
        "order_ref": str(order_code or "")[:10],
    }
    return f"{PAYPAL_RETURN_BASE}?{urlencode(query)}"


def create_tebex_checkout(order_code):
    """Create/reuse a Tebex basket for a pending StreamDex order, using only server-side order data."""
    order_code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", order_code):
        raise ValueError("Ungültiger Bestellcode.")
    order_ref = db.reference(f"shop/orders/{order_code}")
    order = order_ref.get()
    if not isinstance(order, dict) or order.get("status") != "pending":
        raise ValueError("Diese Bestellung ist nicht mehr offen.")
    if order.get("item") == "tourskip":
        raise ValueError("Das Überspringen des Rundgangs kann derzeit nicht über Tebex bezahlt werden.")

    config = _tebex_config()
    if not config:
        raise RuntimeError("Der Tebex-Shop ist noch nicht eingerichtet.")
    now = int(time.time())
    saved_url = str(order.get("tebex_checkout_url") or "")
    try:
        created_at = int(order.get("tebex_created_at") or 0)
    except (TypeError, ValueError):
        created_at = 0
    saved_ident = str(order.get("tebex_basket_ident") or "")
    if (saved_url.startswith("https://") and urlparse(saved_url).hostname in {"checkout.tebex.io", "pay.tebex.io"}
            and re.fullmatch(r"[A-Za-z0-9-]{8,120}", saved_ident)
            and created_at > 0 and 0 <= now - created_at < 7200):
        return saved_url

    ids = order.get("items")
    if not isinstance(ids, list) or not ids:
        raise ValueError("Diese Bestellung enthält keine gültigen Shop-Produkte.")
    package_ids = []
    grants_by_id = {
        str(grant.get("product_id")): grant
        for grant in order.get("licenses", []) if isinstance(grant, dict)
    }
    for item_id in ids:
        grant = grants_by_id.get(str(item_id), {})
        if str(item_id) in {"license_silver", "license_gold"}:
            days = int(grant.get("duration_days") or 0)
            months = int(grant.get("duration_months") or 0)
            term_key = "7d" if days == 7 else ("lifetime" if months == 0 else f"{months}m")
            package_key = f"{item_id}_{term_key}"
            package_id = config["packages"].get(package_key)
            if term_key == "lifetime" and not package_id:
                package_id = config["packages"].get(str(item_id))
        else:
            package_key = str(item_id)
            package_id = config["packages"].get(package_key)
        if not package_id:
            raise ValueError(
                f"Für „{package_key}“ fehlt die Tebex-Paket-ID. Lege für jede Lizenzlaufzeit ein eigenes Tebex-Paket an und trage die ID unter tebex.packages ein."
            )
        package_ids.append(package_id)

    expected_price = Decimal(_price(order.get("price", "0")))
    if expected_price <= 0:
        raise ValueError("Diese Bestellung hat keinen positiven Zahlbetrag und benötigt keinen Tebex-Checkout.")

    basket_response = _tebex_api_request(
        config,
        "POST",
        f"accounts/{config['account_token']}/baskets",
        {
            "complete_url": _tebex_return_url("tebex_return", order.get("name", ""), order_code),
            "cancel_url": _tebex_return_url("tebex_cancel", order.get("name", ""), order_code),
            "complete_auto_redirect": True,
            "custom": {"streamdex_order": order_code},
        },
    )
    basket = _tebex_response_data(basket_response)
    basket_ident = str(basket.get("ident") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{8,120}", basket_ident):
        raise RuntimeError("Tebex hat keine gültige Warenkorb-ID zurückgegeben.")

    for package_id in package_ids:
        _tebex_api_request(
            config,
            "POST",
            f"baskets/{basket_ident}/packages",
            {"package_id": package_id, "quantity": 1},
        )

    if order.get("coupon"):
        _tebex_api_request(
            config,
            "POST",
            f"accounts/{config['account_token']}/baskets/{basket_ident}/coupons",
            {"coupon_code": str(order["coupon"])},
        )

    basket = _tebex_response_data(
        _tebex_api_request(
            config, "GET", f"accounts/{config['account_token']}/baskets/{basket_ident}"
        )
    )
    if str(basket.get("currency") or "").upper() != "EUR":
        raise ValueError("Der Tebex-Warenkorb ist nicht auf EUR eingestellt. Bitte prüfe die Währung deines Tebex-Stores.")
    try:
        tebex_base_price = Decimal(_price(basket.get("base_price")))
    except Exception as exc:
        raise RuntimeError("Tebex hat keinen prüfbaren Warenkorbpreis zurückgegeben.") from exc
    if tebex_base_price != expected_price:
        raise ValueError(
            f"Der Tebex-Preis ({tebex_base_price:.2f} €) stimmt nicht mit der StreamDex-Bestellung ({expected_price:.2f} €) überein. Prüfe Paketpreise und Gutscheine in Tebex."
        )

    links = basket.get("links") if isinstance(basket.get("links"), dict) else {}
    checkout_url = str(links.get("checkout") or "").strip()
    parsed_checkout = urlparse(checkout_url)
    if parsed_checkout.scheme != "https" or parsed_checkout.hostname not in {"checkout.tebex.io", "pay.tebex.io"}:
        raise RuntimeError("Tebex hat keinen gültigen sicheren Checkout-Link zurückgegeben.")

    order_ref.update({
        "payment_provider": "tebex",
        "tebex_basket_ident": basket_ident,
        "tebex_checkout_url": checkout_url,
        "tebex_created_at": now,
        "tebex_package_ids": package_ids,
    })
    return checkout_url


def handle_tebex_return(order_code):
    """Verify the stored Tebex basket with Tebex before granting anything to a StreamDex account."""
    order_code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", order_code):
        return False, "Die Tebex-Rückgabe enthält keinen gültigen Bestellcode."
    order_ref = db.reference(f"shop/orders/{order_code}")
    order = order_ref.get()
    if not isinstance(order, dict):
        return False, "Die StreamDex-Bestellung wurde nicht gefunden."
    if order.get("status") == "paid":
        # Auch eine bereits bezahlte Bestellung erneut idempotent verbuchen:
        # So werden fehlende Entitlements repariert, falls der erste Schreibvorgang
        # nach der Status-Änderung unterbrochen wurde.
        return fulfill(order_code, manual=True, payment_id=f"tebex:{order.get('tebex_basket_ident') or 'already-paid'}")
    if order.get("status") != "pending" or order.get("payment_provider") != "tebex":
        return False, "Diese Bestellung ist nicht mehr für eine Tebex-Zahlung offen."
    basket_ident = str(order.get("tebex_basket_ident") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{8,120}", basket_ident):
        return False, "Der Tebex-Warenkorb ist nicht korrekt mit der Bestellung verknüpft."
    config = _tebex_config()
    if not config:
        return False, "Der Tebex-Shop ist momentan nicht verfügbar. Bitte kontaktiere den StreamDex-Support."

    try:
        basket = _tebex_response_data(
            _tebex_api_request(
                config, "GET", f"accounts/{config['account_token']}/baskets/{basket_ident}"
            )
        )
        if basket.get("complete") is not True:
            return False, "Tebex hat diese Zahlung noch nicht als abgeschlossen bestätigt."
        custom = basket.get("custom") if isinstance(basket.get("custom"), dict) else {}
        if str(custom.get("streamdex_order") or "").upper() != order_code:
            return False, "Die Tebex-Bestellung passt nicht zur StreamDex-Bestellung."
        if str(basket.get("currency") or "").upper() != "EUR":
            return False, "Die bestätigte Tebex-Zahlung hatte nicht die erwartete Währung EUR."
        if Decimal(_price(basket.get("base_price"))) != Decimal(_price(order.get("price", "0"))):
            return False, "Der bestätigte Tebex-Betrag stimmt nicht mit der StreamDex-Bestellung überein."
        ok, message = fulfill(order_code, manual=True, payment_id=f"tebex:{basket_ident}")
        return ok, message
    except Exception as exc:
        print(f"[shop] Tebex return failed ({type(exc).__name__})")
        return False, "Die Tebex-Zahlung konnte nicht verifiziert werden. Bitte versuche es erneut oder kontaktiere den Support."


def _paypal_config():
    """Return server-side PayPal app configuration, or None until secrets are configured."""
    try:
        settings = st.secrets["paypal"]
        client_id = str(settings.get("client_id", "") or "").strip()
        client_secret = str(settings.get("client_secret", "") or "").strip()
        mode = str(settings.get("mode", "sandbox") or "sandbox").strip().lower()
        brand_name = str(settings.get("brand_name", "StreamDex") or "StreamDex").strip()[:127]
    except Exception:
        return None
    if not client_id or not client_secret or mode not in {"sandbox", "live"}:
        return None
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "mode": mode,
        "brand_name": brand_name or "StreamDex",
        "base_url": "https://api-m.paypal.com" if mode == "live" else "https://api-m.sandbox.paypal.com",
    }


def paypal_checkout_enabled():
    """Whether a complete PayPal app config is present in Streamlit Secrets."""
    return _paypal_config() is not None


def _paypal_api_request(config, method, path, payload=None):
    """Call PayPal REST API with server-only credentials and generic browser-safe errors."""
    try:
        token_response = requests.post(
            f"{config['base_url']}/v1/oauth2/token",
            auth=(config["client_id"], config["client_secret"]),
            data={"grant_type": "client_credentials"},
            headers={"Accept": "application/json", "Accept-Language": "de_DE"},
            timeout=15,
        )
        token_response.raise_for_status()
        token_data = token_response.json()
        access_token = str(token_data.get("access_token") or "") if isinstance(token_data, dict) else ""
        if not access_token:
            raise RuntimeError("PayPal access token missing")

        response = requests.request(
            method.upper(),
            f"{config['base_url']}{path}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json=payload,
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise RuntimeError("Unexpected PayPal response")
        return data
    except Exception as exc:
        # Never log credentials, access tokens, or raw provider response bodies.
        print(f"[shop] PayPal API request failed ({type(exc).__name__})")
        raise RuntimeError(
            "PayPal ist gerade nicht erreichbar oder hat die Anfrage abgelehnt. Bitte versuche es erneut."
        ) from None


def _paypal_return_url(route, username, order_code):
    query = {
        "shop": "1",
        route: "1",
        "u": str(username or "")[:100],
        "order_ref": str(order_code or "")[:10],
    }
    return f"{PAYPAL_RETURN_BASE}?{urlencode(query)}"


def create_paypal_checkout(order_code):
    """Create a PayPal order from a server-side pending shop order, never from client-supplied prices."""
    order_code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", order_code):
        raise ValueError("Ungültiger Bestellcode.")
    order_ref = db.reference(f"shop/orders/{order_code}")
    order = order_ref.get()
    if not isinstance(order, dict) or order.get("status") != "pending":
        raise ValueError("Diese Bestellung ist nicht mehr offen.")

    config = _paypal_config()
    if not config:
        raise RuntimeError("Der PayPal-Checkout ist noch nicht konfiguriert.")

    now = int(time.time())
    saved_url = str(order.get("paypal_approval_url") or "")
    try:
        created_at = int(order.get("paypal_created_at") or 0)
    except (TypeError, ValueError):
        created_at = 0
    # Reuse the same approval link for two hours to reduce duplicate payment attempts.
    if (saved_url.startswith("https://") and created_at > 0
            and 0 <= now - created_at < 7200):
        return saved_url

    price = _price(order.get("price", "0"))
    if Decimal(price) <= 0:
        raise ValueError("Kostenlose Bestellungen benötigen keinen PayPal-Checkout.")

    return_url = _paypal_return_url("paypal_return", order.get("name", ""), order_code)
    cancel_url = _paypal_return_url("paypal_cancel", order.get("name", ""), order_code)
    payload = {
        "intent": "CAPTURE",
        "purchase_units": [{
            "reference_id": order_code,
            "custom_id": order_code,
            "invoice_id": order_code,
            "description": str(order.get("item_name") or "StreamDex Game-Module")[:127],
            "amount": {"currency_code": "EUR", "value": price},
        }],
        "payment_source": {
            "paypal": {
                "experience_context": {
                    "brand_name": config["brand_name"],
                    "locale": "de-DE",
                    "shipping_preference": "NO_SHIPPING",
                    "user_action": "PAY_NOW",
                    "return_url": return_url,
                    "cancel_url": cancel_url,
                }
            }
        },
    }
    response = _paypal_api_request(config, "POST", "/v2/checkout/orders", payload)
    paypal_order_id = str(response.get("id") or "").strip()
    links = response.get("links") if isinstance(response.get("links"), list) else []
    approval_url = ""
    for link in links:
        if not isinstance(link, dict) or link.get("rel") not in {"payer-action", "approve"}:
            continue
        candidate = str(link.get("href") or "")
        parsed = urlparse(candidate)
        if parsed.scheme == "https" and parsed.hostname and (
            parsed.hostname == "paypal.com" or parsed.hostname.endswith(".paypal.com")
        ):
            approval_url = candidate
            break
    if not paypal_order_id or not approval_url:
        raise RuntimeError("PayPal hat keinen gültigen Checkout-Link zurückgegeben.")

    order_ref.update({
        "payment_provider": "paypal",
        "paypal_order_id": paypal_order_id,
        "paypal_approval_url": approval_url,
        "paypal_created_at": now,
        "paypal_mode": config["mode"],
    })
    return approval_url


def _find_order_for_paypal_id(paypal_order_id):
    """Find the one pending order to which a PayPal order ID was assigned."""
    orders = db.reference("shop/orders").get() or {}
    if not isinstance(orders, dict):
        return None, None
    for code, order in orders.items():
        if (isinstance(order, dict)
                and str(order.get("paypal_order_id") or "") == paypal_order_id):
            return str(code), order
    return None, None


def handle_paypal_return(paypal_order_id, payer_id=""):
    """Capture only a matching completed EUR payment, then run the existing one-time fulfilment."""
    paypal_order_id = str(paypal_order_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", paypal_order_id):
        return False, "Die PayPal-Rückgabe enthält keine gültige Bestellkennung."
    order_code, order = _find_order_for_paypal_id(paypal_order_id)
    if not order_code or not isinstance(order, dict):
        return False, "Die PayPal-Bestellung wurde in StreamDex nicht gefunden."
    if order.get("status") == "paid":
        # Idempotenter Reparaturlauf fuer bereits bezahlte Bestellungen.
        return fulfill(order_code, manual=True, payment_id=f"paypal:{paypal_order_id}")
    if order.get("status") != "pending" or order.get("payment_provider") != "paypal":
        return False, "Diese Bestellung ist nicht mehr für eine PayPal-Zahlung offen."

    config = _paypal_config()
    if not config:
        return False, "Der PayPal-Checkout ist momentan nicht verfügbar. Bitte melde dich beim StreamDex-Support."

    try:
        result = _paypal_api_request(
            config, "POST", f"/v2/checkout/orders/{paypal_order_id}/capture", {}
        )
        if str(result.get("status") or "").upper() != "COMPLETED":
            return False, "PayPal hat die Zahlung noch nicht als abgeschlossen bestätigt."

        units = result.get("purchase_units")
        if not isinstance(units, list) or not units or not isinstance(units[0], dict):
            return False, "PayPal hat keine überprüfbaren Bestelldetails zurückgegeben."
        unit = units[0]
        external_reference = str(unit.get("custom_id") or unit.get("reference_id") or "")
        if external_reference != order_code:
            return False, "Die PayPal-Zahlung passt nicht zu dieser StreamDex-Bestellung."

        payments = unit.get("payments") if isinstance(unit.get("payments"), dict) else {}
        captures = payments.get("captures") if isinstance(payments.get("captures"), list) else []
        completed = [
            item for item in captures
            if isinstance(item, dict) and str(item.get("status") or "").upper() == "COMPLETED"
        ]
        if not completed:
            return False, "PayPal hat noch keine abgeschlossene Zahlung gemeldet."
        capture = completed[0]
        amount = capture.get("amount") if isinstance(capture.get("amount"), dict) else {}
        if str(amount.get("currency_code") or "").upper() != "EUR":
            return False, "Die PayPal-Zahlung hat eine unerwartete Währung."
        if Decimal(str(amount.get("value") or "0")).quantize(Decimal("0.01")) != Decimal(
            _price(order.get("price", "0"))
        ):
            return False, "Der bestätigte PayPal-Betrag stimmt nicht mit der Bestellung überein."
        capture_id = str(capture.get("id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{5,80}", capture_id):
            return False, "PayPal hat keine gültige Zahlungskennung zurückgegeben."

        capture_ref = db.reference(f"shop/used_paypal_captures/{capture_id}")
        existing = capture_ref.get()
        if existing and (not isinstance(existing, dict) or existing.get("order") != order_code):
            return False, "Diese PayPal-Zahlung wurde bereits einer anderen Bestellung zugeordnet."
        if not existing:
            def reserve(current):
                if current:
                    if isinstance(current, dict) and current.get("order") == order_code:
                        return current
                    raise _Skip()
                return {"order": order_code, "paypal_order_id": paypal_order_id}
            try:
                capture_ref.transaction(reserve)
            except _Skip:
                return False, "Diese PayPal-Zahlung wurde bereits verarbeitet."

        db.reference(f"shop/orders/{order_code}").update({
            "payment_provider": "paypal",
            "paypal_capture_id": capture_id,
            "paypal_captured_at": int(time.time()),
        })
        return fulfill(order_code, manual=True)
    except Exception as exc:
        print(f"[shop] PayPal return failed ({type(exc).__name__})")
        return False, "Die PayPal-Zahlung konnte nicht verifiziert werden. Bitte versuche es erneut oder kontaktiere den Support."


def retry_shop_order(order_code, expected_tid):
    """Prüft eine Bestellung erneut und repariert bezahlte, aber unvollständig freigeschaltete Käufe."""
    code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", code):
        return False, "Der Bestellcode ist ungültig."
    order = db.reference(f"shop/orders/{code}").get()
    if not isinstance(order, dict):
        return False, "Die Bestellung wurde im Shop nicht gefunden."
    if str(order.get("tid") or "") != str(expected_tid or ""):
        return False, "Diese Bestellung gehört nicht zum aktuell ausgewählten Twitch-Konto."

    status = str(order.get("status") or "").lower()
    if status == "paid":
        if order.get("item") == "tourskip":
            db.reference(f"tour_skip/{expected_tid}").set({
                "order": code, "source": "payment", "ts": {".sv": "timestamp"}
            })
            return True, "Das Überspringen des Rundgangs wurde wiederhergestellt."
        # Bereits bezahlte Bestellungen dürfen nur die Lizenzschreibvorgänge reparieren.
        return fulfill(code, manual=True, payment_id=f"repair:{code}")
    if status != "pending":
        return False, f"Die Bestellung hat den Status „{status or 'unbekannt'}“ und kann nicht freigeschaltet werden."

    provider = str(order.get("payment_provider") or "").lower()
    if provider == "tebex":
        return handle_tebex_return(code)
    if provider == "paypal":
        paypal_order_id = str(order.get("paypal_order_id") or "")
        if not paypal_order_id:
            return False, "Zur PayPal-Bestellung fehlt die Zahlungskennung. Bitte kontaktiere den Support."
        return handle_paypal_return(paypal_order_id)
    # StreamElements / bisheriger Tip-Ablauf: Betrag und Bestellcode werden erneut geprüft.
    return fulfill(code)


def _render_order_retry_button(code, state_key, expected_tid):
    if st.button("🔄 Zahlung erneut prüfen / Lizenz freischalten", key=f"retry_shop_order_{code}",
                 use_container_width=True):
        ok, message = retry_shop_order(code, expected_tid)
        if ok:
            st.session_state.pop(state_key, None)
            st.session_state.pop(f"tebex_url_{code}", None)
            st.session_state.pop(f"paypal_url_{code}", None)
            st.session_state["flash"] = message
            st.rerun()
        else:
            st.warning(message)


def _order_box(expected_tid=None):
    key = "skip_order" if st.session_state.get("skip_order") else "order"
    code, price = st.session_state[key]
    with st.container(border=True):
        st.markdown(
            '<div class="sd-shop-eyebrow"><span class="sd-shop-dot"></span> CHECKOUT</div>'
            '<div class="ct">Bestellung abschließen</div>'
            '<div class="cd">Sichere Zahlung und automatische Zuordnung zu deinem StreamDex-Kauf.</div>',
            unsafe_allow_html=True,
        )
        st.markdown('<div class="sd-shop-total-label">Zu zahlen</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="sd-shop-total">{html.escape(str(price))} €</div>', unsafe_allow_html=True)

        tebex = _tebex_config()
        if tebex and key == "order":
            st.markdown(
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">1</span>'
                '<div><b>Sicher mit Tebex bezahlen</b><span>Tebex übernimmt den Checkout. Deine StreamDex-Bestellung wird automatisch zugeordnet.</span></div></div>'
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">2</span>'
                '<div><b>Zu StreamDex zurückkehren</b><span>Die Freischaltung erfolgt erst, nachdem StreamDex den Status direkt bei Tebex geprüft hat.</span></div></div>',
                unsafe_allow_html=True,
            )
            error = st.session_state.pop(f"tebex_error_{code}", "")
            if error:
                st.warning(error)
            saved_order = db.reference(f"shop/orders/{code}").get() or {}
            checkout_url = (
                str(st.session_state.get(f"tebex_url_{code}") or "")
                or str(saved_order.get("tebex_checkout_url") or "")
            )
            if not checkout_url:
                if st.button("Tebex-Checkout vorbereiten", type="primary", use_container_width=True):
                    try:
                        checkout_url = create_tebex_checkout(code)
                    except (RuntimeError, ValueError) as exc:
                        st.session_state[f"tebex_error_{code}"] = str(exc)
                        st.rerun()
                    else:
                        st.session_state[f"tebex_url_{code}"] = checkout_url
            order_now = db.reference(f"shop/orders/{code}").get() or {}
            if str(order_now.get("status") or "") == "paid":
                st.success("Zahlung ist im Shop verbucht. Die Lizenzrechte werden geprüft.")
            elif checkout_url:
                st.link_button(
                    "🔒 Sicher mit Tebex bezahlen",
                    checkout_url,
                    type="primary",
                    use_container_width=True,
                )
                st.caption("Der Zahlbetrag und die Währung werden vor der Freischaltung geprüft. Je nach Land kann Tebex Steuern im Checkout ausweisen.")
            if str(order_now.get("status") or "") in {"pending", "paid"} and expected_tid:
                _render_order_retry_button(code, key, expected_tid)
            if str(order_now.get("status") or "") == "pending" and not order_now.get("tebex_basket_ident"):
                if st.button("Bestellung abbrechen", use_container_width=True, key=f"cancel_order_{code}"):
                    cancel_order(code)
                    st.session_state.pop(key, None)
                    st.rerun()
        elif key == "order" and _paypal_config():
            st.markdown(
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">1</span>'
                '<div><b>Sicher mit PayPal bezahlen</b><span>PayPal bestätigt die Zahlung direkt an StreamDex; danach wird dein Lizenzpaket freigeschaltet.</span></div></div>',
                unsafe_allow_html=True,
            )
            saved_order = db.reference(f"shop/orders/{code}").get() or {}
            paypal_url = str(st.session_state.get(f"paypal_url_{code}") or saved_order.get("paypal_approval_url") or "")
            paypal_error = st.session_state.pop(f"paypal_error_{code}", "")
            if paypal_error:
                st.warning(paypal_error)
            if str(saved_order.get("status") or "") == "paid":
                st.success("Zahlung ist im Shop verbucht. Die Lizenzrechte werden geprüft.")
            elif not paypal_url:
                if st.button("PayPal-Checkout vorbereiten", type="primary", use_container_width=True):
                    try:
                        paypal_url = create_paypal_checkout(code)
                    except (RuntimeError, ValueError) as exc:
                        st.session_state[f"paypal_error_{code}"] = str(exc)
                        st.rerun()
                    else:
                        st.session_state[f"paypal_url_{code}"] = paypal_url
            if paypal_url and str(saved_order.get("status") or "") != "paid":
                st.link_button("💳 Sicher mit PayPal bezahlen", paypal_url, type="primary", use_container_width=True)
            if str(saved_order.get("status") or "") in {"pending", "paid"} and expected_tid:
                _render_order_retry_button(code, key, expected_tid)
            if str(saved_order.get("status") or "") == "pending":
                if st.button("Bestellung abbrechen", use_container_width=True, key=f"cancel_order_{code}"):
                    cancel_order(code)
                    st.session_state.pop(key, None)
                    st.rerun()
        else:
            if key == "order":
                st.info("Tebex ist noch nicht vollständig eingerichtet. Bis dahin bleibt der bisherige StreamElements-Ablauf verfügbar.")
            st.markdown(
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">1</span>'
                '<div><b>Tip-Seite öffnen</b><span>Öffne die StreamElements-Seite und sende den angezeigten Betrag.</span></div></div>'
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">2</span>'
                '<div><b>Bestellcode übernehmen</b><span>Kopiere den Code aus dem Feld unten und füge ihn als Tip-Nachricht ein.</span></div></div>'
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">3</span>'
                '<div><b>Zahlung prüfen</b><span>Nach dem Tip hier prüfen lassen und freischalten.</span></div></div>',
                unsafe_allow_html=True,
            )
            st.code(code, language=None)
            st.link_button(
                "Zur Tip-Seite  ↗",
                st.secrets["streamelements"]["tip_url"],
                type="primary",
                use_container_width=True,
            )
            st.caption(
                f"Öffne StreamElements und sende genau **{price} €** als Tip. "
                f"Füge den Bestellcode **{code}** in die Nachrichten ein. "
                "Nach erfolgreicher Zahlung hier auf „Zahlung prüfen & Lizenz aktivieren“ klicken."
            )
            if expected_tid:
                _render_order_retry_button(code, key, expected_tid)
            else:
                if st.button("Zahlung prüfen & Lizenz aktivieren", type="primary", use_container_width=True):
                    ok, msg = fulfill(code)
                    if ok:
                        st.session_state.pop(key, None)
                        st.session_state["flash"] = msg
                        st.rerun()
                    else:
                        st.warning(msg)
            if st.button("Bestellung abbrechen", use_container_width=True, key=f"cancel_order_{code}"):
                cancel_order(code)
                st.session_state.pop(key, None)
                st.rerun()

def _cart_box(tid, name, items, have, have_features=None):
    durations = st.session_state.setdefault("cart_durations", {})
    ids, total, savings, _ = cart_view(
        st.session_state.get("cart", []), items, have, durations, have_features
    )
    with st.container(border=True):
        st.markdown(
            f'<div class="sd-shop-cart-head"><div class="ct">Dein Warenkorb</div>'
            f'<span class="sd-shop-cart-count">{len(ids)}</span></div>',
            unsafe_allow_html=True,
        )
        if not ids:
            st.markdown(
                '<div class="sd-shop-empty"><strong>Noch ist hier Platz.</strong><br>'
                'Wähle ein Game oder ein Paket und lege die gewünschte Laufzeit fest.</div>',
                unsafe_allow_html=True,
            )
            st.markdown('<div class="sd-shop-legal">🔒 Kaufrechte werden deinem Twitch-Konto zugeordnet.</div>', unsafe_allow_html=True)
            return
        duration_labels = {months: label for months, label in DURATION_OPTIONS + LICENSE_DURATION_OPTIONS}
        for item_id in ids:
            months = int(durations.get(item_id, 0))
            price = duration_price(items[item_id], months)
            left, right = st.columns([5, 1])
            left.markdown(
                f'<div class="sd-shop-cart-line"><b>{html.escape(items[item_id]["name"])}</b><br>'
                f'<span class="sd-shop-total-label">{html.escape(duration_labels.get(months, "Lifetime"))} · '
                f'{price:.2f} €</span></div>',
                unsafe_allow_html=True,
            )
            right.button("✕", key=f"x_{item_id}", on_click=_rm, args=(item_id,), help="Aus dem Warenkorb entfernen")
        st.divider()
        coupon_code = st.session_state.get("coupon")
        valid_coupon, coupon, _message = validate_coupon(coupon_code) if coupon_code else (False, None, "")
        if coupon_code and not valid_coupon:
            st.session_state.pop("coupon", None)
        if valid_coupon:
            col_text, col_remove = st.columns([4, 1])
            col_text.markdown(
                '<div class="sd-shop-cart-line">🎟️ <b>'
                + html.escape(str(coupon["code"]))
                + "</b><br><span class='sd-shop-total-label'>"
                + (f'Guthaben {float(coupon.get("balance") or 0):.2f} €' if coupon.get("type") == "amount"
                   else f'Rabatt {coupon.get("percent")} %')
                + "</span></div>",
                unsafe_allow_html=True,
            )
            col_remove.button("✕", key="x_coupon", on_click=lambda: st.session_state.pop("coupon", None), help="Gutschein entfernen")
        else:
            col_code, col_apply = st.columns([3, 1.5])
            code_input = col_code.text_input(
                "Gutschein- oder Partner-Code", key="coupon_in",
                placeholder="Code eingeben", label_visibility="collapsed",
            )
            if col_apply.button("Einlösen", use_container_width=True):
                good, _coupon, message = validate_coupon(code_input)
                if good:
                    st.session_state["coupon"] = code_input.strip().upper()
                    st.rerun()
                else:
                    st.error(message)
        final, discount = apply_coupon(total, coupon if valid_coupon else None)
        st.markdown('<div class="sd-shop-total-label">Gesamtsumme</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="sd-shop-total">{final:.2f} €</div>'
            + (f'<span class="old">{total:.2f} €</span>' if discount > 0 else ""),
            unsafe_allow_html=True,
        )
        agree = st.checkbox(
            "Ich stimme der sofortigen Freischaltung zu und bestätige die Hinweise zum Widerrufsrecht."
        )
        if st.button(
            "🎁 Kostenlos freischalten" if final == 0 else "Sichere Bestellung erstellen",
            type="primary", disabled=not agree, use_container_width=True,
        ):
            try:
                order_code, order_price = create_cart_order(
                    tid, name, ids, items, coupon_code if valid_coupon else "",
                    st.session_state.get("gift_data"), durations=durations,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state["cart"] = []
                st.session_state["cart_durations"] = {}
                if Decimal(order_price) == 0:
                    ok, message = fulfill(order_code, manual=True)
                    if ok:
                        st.session_state["flash"] = message
                        st.session_state["download_order_code"] = order_code
                    else:
                        st.error(message)
                else:
                    st.session_state["order"] = (order_code, order_price)
                    if paypal_checkout_enabled():
                        try:
                            st.session_state[f"paypal_url_{order_code}"] = create_paypal_checkout(order_code)
                        except (RuntimeError, ValueError) as exc:
                            st.session_state[f"paypal_error_{order_code}"] = str(exc)
                st.rerun()
def render_shop(games):
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="sd-shop-hero">'
        '<div class="sd-shop-eyebrow"><span class="sd-shop-dot"></span> STREAMDEX OS · LIZENZ-SHOP</div>'
        '<h1>Mach deinen Stream <span>interaktiver.</span></h1>'
        '<p>Wähle FREE, SILBER oder GOLD. SILBER und GOLD sind einmalige Lizenzen mit fester Laufzeit – keine Abos und keine automatische Verlängerung.</p>'
        '<div class="sd-shop-hero-foot"><span>🆓 FREE</span><span>🥈 SILBER</span><span>🥇 GOLD</span><span>🗓️ 7 Tage bis Lifetime</span><span>✓ Keine automatische Verlängerung</span></div>'
        '</div>',
        unsafe_allow_html=True,
    )
    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))
        st.balloons()
    ensure_catalog_items(games)
    migrate_all_legacy_paid_orders()
    cfg = shop_settings()
    if cfg.get("banner"):
        st.markdown(f'<div class="banner">📣 {html.escape(str(cfg["banner"]))}</div>', unsafe_allow_html=True)
    if cfg.get("open", True) is False:
        st.markdown(
            '<div class="sd-shop-empty"><strong>Shop gerade pausiert.</strong><br>'
            'Der Verkauf ist aktuell geschlossen. Bereits freigeschaltete Games bleiben erhalten. Schau später wieder vorbei.</div>',
            unsafe_allow_html=True,
        )
        return

    st.markdown('<div class="sd-shop-section-title">01 · Dein Twitch-Kanal</div>', unsafe_allow_html=True)
    st.markdown('<div class="sd-shop-section-sub">Damit deine Käufe beim richtigen Kanal landen, wähle zuerst dein registriertes Konto aus.</div>', unsafe_allow_html=True)
    with st.container(border=True):
        account_col, helper_col = st.columns([1.1, 1], gap="large", vertical_alignment="center")
        with account_col:
            name = st.text_input(
                "Twitch-Name",
                value=str(st.query_params.get("u", "")),
                placeholder="z. B. mein_twitchkanal",
                help="Verwende den Twitch-Namen, mit dem du StreamDex bereits einmal gestartet hast.",
            )
        with helper_col:
            st.markdown(
                '<div class="sd-shop-account-copy"><span class="sd-shop-account-tag">● KANAL-ZUORDNUNG</span>'
                '<p>Dein Kauf wird deinem Streamer-Konto zugeordnet. Du musst dich nicht mit deinem Twitch-Passwort im Shop anmelden.</p>'
                '<p>Dein Kanal muss StreamDex mindestens einmal gestartet haben, damit er hier gefunden wird.</p></div>',
                unsafe_allow_html=True,
            )
    if not name.strip():
        st.markdown(
            '<div class="sd-shop-empty"><strong>Starte mit deinem Twitch-Namen.</strong><br>'
            'Sobald dein registrierter Kanal erkannt wurde, kannst du Games auswählen und zum Warenkorb hinzufügen.</div>',
            unsafe_allow_html=True,
        )
        return
    tid, profile = find_streamer(name)
    if not tid:
        st.error("Kanal nicht gefunden. Starte StreamDex einmal mit diesem Twitch-Account und versuche es danach erneut.")
        return
    if st.session_state.get("cart_tid") != tid:
        st.session_state.update(cart=[], cart_tid=tid)
        st.session_state.pop("order", None)
        st.session_state.pop("download_order_code", None)
        st.session_state.pop("coupon", None)
    have_features = owned_features(tid)
    have = owned_games(tid)
    all_items = load_items(active_only=False)
    # Der öffentliche Shop bietet ausschließlich die drei Lizenzstufen an; auch deaktivierte Lizenzen bleiben sichtbar.
    items = {key: all_items[key] for key in ("license_silver", "license_gold") if key in all_items}
    if not items:
        st.info("Aktuell gibt es keine aktiven Angebote.")
        return
    st.markdown(
        '<div class="sd-shop-account"><div class="sd-shop-account-tag">✓ KANAL ERKANNT</div>'
        f'<div class="ct">{html.escape(str(profile.get("twitch_username") or name))}</div>'
        f'<div class="sd-shop-account-copy">StreamDex-Version: {html.escape(str(profile.get("app_version", "?")))} · '
        f'{len(have)} Game(s) bereits freigeschaltet</div></div>',
        unsafe_allow_html=True,
    )

    gift = st.toggle(
        "🎁 Als Geschenk für diesen Kanal kaufen",
        value=str(st.query_params.get("gift", "")) == "1",
        help="Die gekauften Games werden für den oben ausgewählten Twitch-Kanal freigeschaltet.",
    )
    st.session_state["gift_data"] = None
    if gift:
        with st.container(border=True):
            st.markdown('<div class="ct">Eine kleine Nachricht mitschicken</div>', unsafe_allow_html=True)
            gift_from_col, gift_msg_col = st.columns(2)
            gift_from = gift_from_col.text_input("Dein Name (optional)", max_chars=40, placeholder="Dein Twitch-Name")
            gift_message = gift_msg_col.text_input("Grußnachricht (optional)", max_chars=100, placeholder="Viel Spaß mit den Games!")
            st.session_state["gift_data"] = {"from": gift_from.strip(), "msg": gift_message.strip()}
            st.caption("Der Empfänger bekommt die Freischaltung automatisch nach erfolgreicher Zahlung.")

    st.markdown('<div class="sd-shop-section-title">02 · Wähle deine Lizenz</div>', unsafe_allow_html=True)
    st.markdown('<div class="sd-shop-section-sub">Im StreamDex-Shop gibt es nur FREE, SILBER und GOLD. Alle anderen Einzelmodule und Spielepakete werden hier nicht angeboten.</div>', unsafe_allow_html=True)
    cart = st.session_state.get("cart", [])
    free_col, silver_col, gold_col = st.columns(3, gap="medium")
    with free_col:
        with st.container(border=True):
            st.markdown('<div class="sd-shop-card-top"><span class="sd-shop-kind">KOSTENLOS</span><span class="sd-shop-state">✓ Immer verfügbar</span></div><div class="sd-shop-icon">🆓</div><div class="ct">StreamDex FREE</div><div class="cd">Der kostenlose Einstieg in StreamDex. Kein Kauf und keine Laufzeit.</div><div class="sd-shop-price-row"><div class="price">0,00 <span class="unit">EUR · dauerhaft kostenlos</span></div></div>', unsafe_allow_html=True)
            st.caption("FREE benötigt keine Bestellung und wird nicht in den Warenkorb gelegt.")
    with silver_col:
        if "license_silver" in items:
            _card("license_silver", items["license_silver"], items, have, cart, have_features)
    with gold_col:
        if "license_gold" in items:
            _card("license_gold", items["license_gold"], items, have, cart, have_features)
    _, right = st.columns([2.15, 1], gap="large")
    with right:
        if st.session_state.get("order"):
            _order_box(expected_tid=tid)
        else:
            _cart_box(tid, profile.get("twitch_username"), items, have, have_features)

    with st.expander("Rechtliches & Hilfe"):
        settings = st.secrets.get("shop", {})
        st.markdown(
            f"[Impressum]({settings.get('impressum_url', '#')}) · "
            f"[AGB]({settings.get('agb_url', '#')}) · "
            f"[Widerruf]({settings.get('widerruf_url', '#')})"
        )
        st.caption("Fragen zur Freischaltung? Prüfe zuerst den Bestellcode und den Status der Zahlung.")


SKIP_PRICE = "2.00"


def render_tour_skip():
    """Öffentliche Seite /?skip=1&u=<twitchname>: 2 € Spende, um den Rundgang in der App zu überspringen."""
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="hero"><h1>⏭ Rundgang überspringen</h1><p>Einmalig 2 € für FREE. Mit einer aktiven SILBER- oder GOLD-Lizenz ist das Überspringen bereits enthalten.</p>'
                '<div class="steps"><span>1 · Twitch-Name eingeben</span><span>2 · Code erzeugen</span><span>3 · Per Tip bezahlen</span><span>4 · In der App prüfen</span></div></div>',
                unsafe_allow_html=True)
    name = st.text_input("Dein Twitch-Name", value=str(st.query_params.get("u", "")), placeholder="z.B. meinkanal")
    if not name.strip():
        st.info("Gib deinen Twitch-Namen ein. Du musst die Streamdex-App mindestens einmal gestartet haben.")
        return
    tid, p = find_streamer(name)
    if not tid:
        st.error("Kein Konto mit diesem Namen gefunden. Starte die Streamdex-App einmal mit deinem Twitch-Account.")
        return
    if st.session_state.get("skip_tid") != tid:
        st.session_state.pop("skip_order", None)
        st.session_state["skip_tid"] = tid
    _sync_tour_skip_license_access(tid)
    skip_record = db.reference(f"tour_skip/{tid}").get()
    if skip_record:
        if isinstance(skip_record, dict) and skip_record.get("source") == "license":
            st.success(
                f"✅ Das Überspringen des Rundgangs ist für **{p.get('twitch_username')}** "
                f"über die aktive **{skip_record.get('tier', 'SILBER')}-Lizenz** enthalten."
            )
        else:
            st.success(f"✅ Für **{p.get('twitch_username')}** ist das Überspringen schon freigeschaltet. Klicke in der App auf „Ich habe bezahlt – prüfen“.")
        return
    if not st.session_state.get("skip_order"):
        st.caption(f"Konto: **{p.get('twitch_username')}**")
        if st.button(f"🧾 Bestellcode für {SKIP_PRICE} € erzeugen", type="primary"):
            code = "SDX-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
            db.reference(f"shop/orders/{code}").set({
                "tid": tid, "name": p.get("twitch_username"), "item": "tourskip", "item_name": "Rundgang überspringen",
                "items": [], "games": [], "price": SKIP_PRICE, "gross": SKIP_PRICE, "status": "pending", "ts": {".sv": "timestamp"}})
            st.session_state["skip_order"] = (code, SKIP_PRICE)
            st.rerun()
    else:
        _order_box(expected_tid=tid)
    with st.expander("Rechtliches"):
        sec = st.secrets.get("shop", {})
        st.markdown(f"[Impressum]({sec.get('impressum_url', '#')}) · [AGB]({sec.get('agb_url', '#')}) · [Widerruf]({sec.get('widerruf_url', '#')})")


def admin_free_week_panel():
    """Global timed access override shown inside Admin → Game-Freigaben."""
    st.subheader("🎉 Free Weekend / Free Week – zeitlich begrenzte globale Freigabe")
    free_cfg = db.reference("shop/free_week").get() or {}
    with st.form("shop_free_week"):
        fw_enabled = st.toggle("Free Week aktivieren", value=bool(free_cfg.get("enabled", False)))
        current_features = [key for key in free_cfg.get("features", []) if key in FEATURE_LABELS and not key.startswith("legacy.")]
        saved_tier = str(free_cfg.get("license_tier") or "").upper()
        tier_options = ["Eigene Funktionsauswahl", "SILBER komplett testen", "GOLD komplett testen"]
        tier_index = 1 if saved_tier == "SILBER" else (2 if saved_tier == "GOLD" else 0)
        fw_mode = st.selectbox("Freigabe für das Free Weekend / Free Week", tier_options, index=tier_index)
        fw_tier = "SILBER" if fw_mode.startswith("SILBER") else ("GOLD" if fw_mode.startswith("GOLD") else "")
        if fw_tier == "SILBER":
            fw_features = list(SILVER_FEATURES)
            st.caption("Alle SILBER-Funktionen werden im gewählten Zeitraum testweise freigegeben.")
        elif fw_tier == "GOLD":
            fw_features = list(GOLD_FEATURES)
            st.caption("Alle SILBER- und GOLD-Funktionen werden im gewählten Zeitraum testweise freigegeben.")
        else:
            fw_features = st.multiselect(
                "Einzelne Inhalte für alle freigeben",
                options=[key for key in FEATURE_LABELS if not key.startswith("legacy.")],
                default=current_features,
                format_func=lambda key: FEATURE_LABELS[key],
            )
        shop_tz = ZoneInfo("Europe/Berlin")
        now_local = datetime.now(shop_tz)
        current_start = datetime.fromtimestamp(int(free_cfg.get("starts_at_ms") or int(now_local.timestamp() * 1000)) / 1000, shop_tz)
        current_end = datetime.fromtimestamp(int(free_cfg.get("ends_at_ms") or int((now_local + timedelta(days=7)).timestamp() * 1000)) / 1000, shop_tz)
        fw_start_date = st.date_input("Startdatum", value=current_start.date(), key="shop_fw_start_date")
        fw_start_time = st.time_input("Startzeit", value=current_start.time().replace(second=0, microsecond=0), key="shop_fw_start_time")
        fw_end_date = st.date_input("Enddatum", value=current_end.date(), key="shop_fw_end_date")
        fw_end_time = st.time_input("Endzeit", value=current_end.time().replace(second=0, microsecond=0), key="shop_fw_end_time")
        fw_saved = st.form_submit_button("Free Weekend speichern")
    if fw_saved:
        start_dt = datetime.combine(fw_start_date, fw_start_time, tzinfo=ZoneInfo("Europe/Berlin"))
        end_dt = datetime.combine(fw_end_date, fw_end_time, tzinfo=ZoneInfo("Europe/Berlin"))
        start_ms = int(start_dt.timestamp() * 1000)
        end_ms = int(end_dt.timestamp() * 1000)
        if fw_enabled and not fw_features:
            st.error("Bitte mindestens einen Inhalt für die Free Week auswählen.")
        elif end_ms <= start_ms:
            st.error("Das Ende muss nach dem Start liegen.")
        else:
            free_week_payload = {
                "enabled": bool(fw_enabled), "features": fw_features if fw_enabled else [],
                "starts_at_ms": start_ms, "ends_at_ms": end_ms,
                "updated_at_ms": int(time.time() * 1000),
            }
            if fw_tier:
                free_week_payload["license_tier"] = fw_tier
            db.reference("shop/free_week").set(free_week_payload)
            db.reference("game_flags/free_week").set(free_week_payload)
            st.success("Free Week gespeichert. Die Freigabe gilt für alle Nutzer nur innerhalb des gewählten Zeitfensters.")
            st.rerun()


def admin_shop_panel(games):
    items = load_items(active_only=False)
    cfg = shop_settings()
    st.subheader("⚙️ Shop-Einstellungen (global)")
    with st.form("shop_cfg"):
        op = st.toggle("Shop geöffnet", value=cfg.get("open", True))
        bn = st.text_input("Banner-Hinweis (optional, oben im Shop)", value=cfg.get("banner", ""), max_chars=200)
        if st.form_submit_button("💾 Speichern"):
            db.reference("shop/settings").set({"open": op, "banner": bn.strip()})
            st.success("Gespeichert.")
    st.caption("Globale Game-Freigaben bleiben standardmäßig deaktiviert. Kostenlose Zugänge werden ausschließlich über eine zeitlich begrenzte Free Week geöffnet.")


    st.subheader("💶 Preise & Sichtbarkeit")
    game_items = [(k, v) for k, v in items.items() if v.get("kind", "game") == "game"]
    license_items = [(k, v) for k, v in items.items() if v.get("product_type") == "platform_license"]
    pack_items = [(k, v) for k, v in items.items() if v.get("kind") == "pack" and v.get("product_type") != "platform_license"]
    active_count = sum(1 for _, item in items.items() if item.get("active", True))
    configured_count = sum(1 for _, item in items.items() if all(duration_price(item, months) is not None for months, _ in (LICENSE_DURATION_OPTIONS if item.get("product_type") == "platform_license" else DURATION_OPTIONS)))
    m1, m2, m3 = st.columns(3)
    m1.metric("Artikel gesamt", len(items))
    m2.metric("Im Shop aktiv", active_count)
    m3.metric("Vollständig bepreist", f"{configured_count}/{len(items)}")
    st.caption("Ein StreamDex-Download für alle. Du verwaltest hier Produktrechte, Laufzeitpreise und die Sichtbarkeit im Shop.")
    st.caption("FREE · 0,00 €: Basiszugang ohne Kauf. SILBER und GOLD gibt es als einmalige Lizenz für 7 Tage, 1 Monat, 3 Monate, 6 Monate, 1 Jahr oder Lifetime. Keine Abos, keine automatische Verlängerung. Für Tebex benötigt jede Laufzeit eine eigene Paket-ID (z. B. license_silver_7d oder license_gold_12m) unter tebex.packages.")
    st.markdown("""
    <style>
    .st-key-shop_admin_card_slot [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_megaslot [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_steal [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_raffel [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_gambel [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_hilo [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_raffle [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_fishing [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_mining [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_farming [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_race [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_arena [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_casino [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_abenteuer [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_action [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_komplett [data-testid="stVerticalBlockBorderWrapper"] {
      border: 1px solid rgba(139,92,246,.28) !important;
      border-radius: 16px !important;
      box-shadow: 0 8px 24px rgba(3,7,18,.18), inset 0 1px 0 rgba(255,255,255,.025);
    }
    .shop-admin-pill { display:inline-block; border-radius:999px; padding:3px 9px; font-size:.72rem;
      font-weight:800; letter-spacing:.02em; background:rgba(139,92,246,.14); border:1px solid rgba(167,139,250,.25); color:#c4b5fd; }
    .shop-admin-ready { color:#86efac; background:rgba(34,197,94,.10); border-color:rgba(34,197,94,.24); }
    .shop-admin-missing { color:#fbbf24; background:rgba(245,158,11,.10); border-color:rgba(245,158,11,.24); }
    </style>
    """, unsafe_allow_html=True)
    if not items:
        st.info("Noch kein Katalog. Er wird beim ersten Shop-Aufruf angelegt oder unten über „Standard-Katalog“.")
    else:
        filter_col, search_col = st.columns([1, 2], vertical_alignment="bottom")
        item_filter = filter_col.selectbox(
            "Produkttyp",
            ["Alle Artikel", "🎮 Einzel-Games", "🎁 Packs", "💎 Plattform-Lizenzen"],
            key="shop_admin_item_filter",
        )
        search = search_col.text_input(
            "Artikel suchen",
            placeholder="Name oder Artikel-ID eingeben …",
            key="shop_admin_item_search",
        ).strip().lower()
        if item_filter == "🎮 Einzel-Games":
            visible_items = game_items
        elif item_filter == "🎁 Packs":
            visible_items = pack_items
        elif item_filter == "💎 Plattform-Lizenzen":
            visible_items = license_items
        else:
            visible_items = list(items.items())
        if search:
            visible_items = [
                (item_id, item) for item_id, item in visible_items
                if search in item_id.lower()
                or search in str(item.get("name", "")).lower()
                or search in str(item.get("desc", "")).lower()
            ]
        if not visible_items:
            st.info("Keine Artikel passen zu deiner Suche.")
        else:
            for row_start in range(0, len(visible_items), 2):
                cols = st.columns(2, gap="medium")
                for col, (item_id, item) in zip(cols, visible_items[row_start:row_start + 2]):
                    with col:
                        with st.container(border=True, key=f"shop_admin_card_{item_id}"):
                            label = str(item.get("name", item_id))
                            kind = item.get("kind", "game")
                            is_license = item.get("product_type") == "platform_license"
                            kind_label = "💎 PLATTFORM-LIZENZ" if is_license else ("🎁 PACK" if kind == "pack" else "🎮 EINZEL-GAME")
                            configured_terms = len(item.get("duration_prices", {})) if isinstance(item.get("duration_prices"), dict) else 0
                            item_duration_options = LICENSE_DURATION_OPTIONS if is_license else DURATION_OPTIONS
                            ready_terms = sum(1 for months, _ in item_duration_options if duration_price(item, months) is not None)
                            ready = ready_terms == len(item_duration_options)
                            state_label = f"{ready_terms}/{len(item_duration_options)} Lizenzlaufzeiten konfiguriert" if is_license else f"{ready_terms}/{len(item_duration_options)} Laufzeiten konfiguriert"
                            state_class = "shop-admin-ready" if ready else "shop-admin-missing"
                            st.markdown(
                                f"<div style='display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap'>"
                                f"<span class='shop-admin-pill'>{html.escape(kind_label)}</span>"
                                f"<span class='shop-admin-pill {state_class}'>{html.escape(state_label)}</span></div>"
                                f"<h3 style='margin:.65rem 0 .15rem;font-size:1.05rem'>{html.escape(label)}</h3>",
                                unsafe_allow_html=True,
                            )
                            description = str(item.get("desc") or "").strip()
                            if description:
                                st.caption(description)
                            with st.form(f"shop_admin_edit_{item_id}"):
                                current_prices = item.get("duration_prices") if isinstance(item.get("duration_prices"), dict) else {}
                                price_values = {}
                                if is_license:
                                    st.caption("Einmalige Lizenzpreise: 7 Tage, 1 Monat, 3 Monate, 6 Monate, 1 Jahr oder Lifetime. Keine automatische Verlängerung.")
                                else:
                                    st.caption("Lege für dieses Produkt eigene Preise für jede Laufzeit fest.")
                                price_cols = st.columns(3)
                                item_duration_options = LICENSE_DURATION_OPTIONS if is_license else DURATION_OPTIONS
                                for index, (months, duration_label) in enumerate(item_duration_options):
                                    duration_key = "7d" if months == -7 else ("lifetime" if months == 0 else str(months))
                                    raw_value = current_prices.get(duration_key)
                                    try:
                                        default_value = float(raw_value) if raw_value not in (None, "") else None
                                    except (TypeError, ValueError):
                                        default_value = None
                                    if default_value is None and is_license:
                                        default_value = float(PRODUCT_CATALOG[item_id]["duration_prices"][duration_key])
                                    column = price_cols[index % len(price_cols)]
                                    price_values[duration_key] = column.number_input(
                                        duration_label + " (€)", min_value=0.50, max_value=500.00,
                                        step=0.50, value=default_value, format="%.2f",
                                        placeholder="Preis eintragen", key=f"shop_admin_price_{item_id}_{duration_key}",
                                    )
                                active = st.toggle(
                                    "Im Shop sichtbar",
                                    value=bool(item.get("active", False)),
                                    key=f"shop_admin_active_{item_id}",
                                )
                                saved = st.form_submit_button(
                                    "Lizenzpreise speichern" if is_license else "Laufzeitpreise speichern",
                                    type="primary",
                                    use_container_width=True,
                                )
                            if saved:
                                if len(price_values) != len(item_duration_options) or any(value is None or not 0.50 <= float(value) <= 500.00 for value in price_values.values()):
                                    st.error("Bitte trage alle sechs Laufzeitpreise zwischen 0,50 € und 500,00 € ein.")
                                else:
                                    saved_prices = {key: round(float(value), 2) for key, value in price_values.items()}
                                    patch = {
                                        "price": float(price_values["lifetime"]),
                                        "duration_prices": saved_prices,
                                        "pricing_required": False,
                                        "active": bool(active),
                                    }
                                    db.reference(f"shop/items/{item_id}").update(patch)
                                    st.toast(f"{label} gespeichert.", icon="✅")
                                    st.rerun()
    with st.expander("🧰 Artikel bearbeiten / neu anlegen / Standard-Katalog"):
        editable_items = [key for key, value in items.items() if value.get("product_type") != "platform_license"]
        pick = st.selectbox("Artikel", ["➕ Neu"] + editable_items, key="shop_pick")
        cur = items.get(pick, {})
        with st.form("shop_item"):
            iid = st.text_input("Artikel-ID (a-z, 0-9, _)", value="" if pick == "➕ Neu" else pick, disabled=pick != "➕ Neu")
            nm = st.text_input("Name", value=cur.get("name", ""))
            ds = st.text_area("Beschreibung", value=cur.get("desc", ""))
            kd = st.selectbox("Typ", ["game", "pack"], index=1 if cur.get("kind") == "pack" else 0)
            pr = st.number_input("Preis (€)", 0.5, 500.0, float(cur.get("price", 4.99)), 0.5)
            gm = st.multiselect("Schaltet frei", list(games), default=[g for g in cur.get("games", []) if g in games], format_func=lambda k: games[k])
            act = st.checkbox("Aktiv", value=cur.get("active", True))
            dl_url = st.text_input("Direkter Download-Link (HTTPS; nur Einzel-Games)", value=cur.get("download_url", ""), disabled=kd == "pack", help="Link zur ZIP- oder EXE-Datei dieses Games. Wird erst nach bezahlter Bestellung angezeigt.")
            if st.form_submit_button("💾 Speichern"):
                key = (iid if pick == "➕ Neu" else pick).strip().lower()
                if not key.replace("_", "").isalnum() or not nm.strip() or not gm:
                    st.error("ID, Name und mindestens ein Game sind Pflicht.")
                elif kd == "game" and len(gm) != 1:
                    st.error("Ein Einzel-Game-Artikel muss genau ein Game freischalten. Nutze für mehrere Games den Typ „pack“.")
                elif dl_url.strip() and kd == "game" and not _safe_download_url(dl_url):
                    st.error("Der Download-Link muss eine gültige HTTPS-Adresse ohne Zugangsdaten enthalten.")
                else:
                    db.reference(f"shop/items/{key}").set({"kind": kd, "name": nm.strip(), "desc": ds.strip(), "price": pr, "games": gm,
                                                          "active": act, "sort": cur.get("sort", 50 if kd == "game" else 150),
                                                          "download_url": _safe_download_url(dl_url) if kd == "game" else ""})
                    st.rerun()
        if pick != "➕ Neu" and st.button("🗑️ Artikel löschen"):
            db.reference(f"shop/items/{pick}").delete()
            st.rerun()
        st.divider()
        ok = st.checkbox("Produktkatalog (8 Einzel-Games + 7 Packs + SILBER + GOLD) neu anlegen. Überschreibt ALLE Artikel und Preise!")
        if st.button("♻️ Standard-Katalog anlegen", disabled=not ok):
            db.reference("shop/items").set(default_items(games))
            st.rerun()

    st.subheader("🧾 Bestellungen")
    orders = db.reference("shop/orders").get() or {}
    df = pd.DataFrame([dict(o, order_id=k) for k, o in orders.items() if isinstance(o, dict)])
    if df.empty:
        st.info("Noch keine Bestellungen.")
        return
    df["price"] = df["price"].astype(float)
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.tz_convert("Europe/Berlin").dt.strftime("%d.%m.%Y %H:%M")
    pend = df[df["status"] == "pending"]["order_id"].tolist()
    if pend:
        c1, c2 = st.columns([3, 1])
        code = c1.selectbox("Offene Bestellung manuell verbuchen (Tip ohne/mit falschem Code)", pend)
        if c2.button("✅ Verbuchen"):
            st.info(fulfill(code, manual=True)[1])
    paid = df[df["status"] == "paid"]
    c1, c2 = st.columns(2)
    c1.metric("Umsatz (brutto, vor Gebühren)", f"{paid['price'].sum():.2f} €")
    c2.metric("Bezahlte Bestellungen", len(paid))
    # Alte Bestellungen behalten ihren ursprünglichen item_name. Die Laufzeit wird
    # deshalb zusätzlich aus dem gespeicherten Lizenzbeleg gelesen und sichtbar gemacht.
    duration_by_order = {
        str(code): _order_duration_label(order)
        for code, order in orders.items() if isinstance(order, dict)
    }
    df["Laufzeit"] = df["order_id"].map(lambda code: duration_by_order.get(str(code), "Laufzeit nicht gespeichert"))
    df["Artikel / Laufzeit"] = df.apply(
        lambda row: (
            str(row.get("item_name") or "")
            if str(row.get("item_name") or "").endswith(" · " + str(row.get("Laufzeit") or ""))
            or str(row.get("Laufzeit") or "") in {"Laufzeit nicht gespeichert", "Nicht hinterlegt"}
            else f"{row.get('item_name') or ''} · {row.get('Laufzeit')}"
        ),
        axis=1,
    )
    st.dataframe(
        df[["ts", "name", "Artikel / Laufzeit", "Laufzeit", "price", "status", "order_id"]
           + [c for c in ("gift_from", "gift_msg") if c in df]].sort_values("ts", ascending=False),
        hide_index=True, use_container_width=True,
    )
    with st.expander("🗑️ Bestellungen löschen"):
        lab = {r.order_id: f"{r.order_id} · {r.name} · {str(r.item_name)[:40]} · {r.price:.2f} € · {r.status}" for r in df.itertuples()}
        sel = st.multiselect("Bestellungen", list(lab), format_func=lab.get)
        rv = st.checkbox("Bei bezahlten Bestellungen auch die Freischaltung entziehen (z. B. Rückerstattung)")
        sure = st.checkbox("Ja, endgültig löschen")
        if st.button("🗑️ Löschen", disabled=not (sel and sure)):
            if rv:
                revoke_by_user = {}
                for code in sel:
                    order = orders.get(code) or {}
                    if isinstance(order, dict) and order.get("status") == "paid" and order.get("tid"):
                        revoke_by_user.setdefault(str(order["tid"]), set()).add(str(code))
                for tid, revoked_codes in revoke_by_user.items():
                    rebuild_user_entitlements(tid, exclude_orders=revoked_codes)
            for code in sel:
                order = orders.get(code) or {}
                release_credit(order)
                if isinstance(order, dict) and order.get("tid"):
                    db.reference(f"shop/licenses/{order['tid']}/{code}").delete()
                db.reference(f"shop/orders/{code}").delete()
            st.rerun()


def protected_games(tid, exclude=()):
    """Games, die durch andere bezahlte Bestellungen geschützt bleiben (Beta zählt nicht als Kauf)."""
    keep = set()
    orders = db.reference("shop/orders").get() or {}
    for order_id, order in orders.items() if isinstance(orders, dict) else ():
        if (isinstance(order, dict) and str(order.get("tid") or "") == str(tid)
                and order.get("status") == "paid" and order_id not in exclude):
            keep |= set(order.get("games", []))
    return keep


def rebuild_user_entitlements(tid, exclude_orders=()):
    """Rebuild effective rights from all remaining paid orders after a refund/revocation."""
    tid = str(tid or "").strip()
    excluded = {str(code) for code in exclude_orders}
    if not tid:
        return
    db.reference(f"shop/entitlements/{tid}").delete()
    db.reference(f"game_flags/streamers/{tid}/_features").delete()

    # Remove the legacy bool mirrors first; the remaining paid orders recreate only
    # Lifetime compatibility flags. Term licences remain feature records with expiry.
    flags_ref = db.reference(f"game_flags/streamers/{tid}")
    old_flags = flags_ref.get() or {}
    if isinstance(old_flags, dict):
        for game in GAME_FEATURES:
            flags_ref.child(game).delete()

    orders = db.reference("shop/orders").get() or {}
    if not isinstance(orders, dict):
        return
    for order_id, order in orders.items():
        if (str(order_id) in excluded or not isinstance(order, dict)
                or str(order.get("tid") or "") != tid or order.get("status") != "paid"
                or order.get("item") == "tourskip"):
            continue
        if isinstance(order.get("licenses"), list):
            _apply_order_license(order, str(order_id))
        elif _order_access_features(order):
            _apply_order_license(order, str(order_id), force_lifetime=True)


def set_beta(tid, name, games, scope, note):
    """Speichert nur den Beta-Tester-Status. Beta verleiht keine Shop-/Game-Lizenz."""
    db.reference(f"shop/beta/{tid}").set({
        "name": name, "games": list(games), "scope": scope, "note": note,
        "ts": {".sv": "timestamp"},
    })


def remove_beta(tid):
    """Entfernt nur den Beta-Status; bezahlte Lizenzen bleiben davon unberührt."""
    db.reference(f"shop/beta/{tid}").delete()


def admin_beta_panel(games, rows):
    migrate_all_legacy_paid_orders()
    st.subheader("🧪 Beta-Tester")
    st.caption("Der Beta-Status steuert ausschließlich den Zugang zu Beta-Builds und Tests. Er verleiht in v6.0.0 keine Shop- oder Game-Lizenzen. "
               "Game-Funktionen werden ausschließlich durch bezahlte Lizenzen oder eine aktive Free Week freigeschaltet.")
    names = {r["tid"]: r["name"] for r in rows}
    with st.form("beta"):
        sel = st.multiselect("Streamer (mehrere möglich)", list(names), format_func=names.get)
        scope = st.radio("Umfang", ["Alles (alle Games)", "Nur ausgewählte Games"], horizontal=True)
        gm = st.multiselect("Games (bei „Nur ausgewählte“)", list(games), format_func=lambda k: games[k])
        note = st.text_input("Notiz (z. B. testet die neue Arena)")
        if st.form_submit_button("🧪 Beta-Status setzen"):
            allg = scope.startswith("Alles")
            g = list(games) if allg else gm
            if not sel or not g:
                st.error("Bitte Streamer und (bei „Nur ausgewählte“) mindestens ein Game wählen.")
            else:
                for t in sel:
                    set_beta(t, names[t], g, "all" if allg else "some", note.strip())
                st.success(f"{len(sel)} Streamer als Beta-Tester gesetzt. Aktiv in der App nach ca. 1 Minute.")
    beta = db.reference("shop/beta").get() or {}
    if not beta:
        return
    st.dataframe(pd.DataFrame([{"Streamer": names.get(t, v.get("name", t)), "Umfang": "Alles" if v.get("scope") == "all" else ", ".join(games.get(g, g) for g in v.get("games", [])),
                                "Notiz": v.get("note", "")} for t, v in beta.items() if isinstance(v, dict)]), hide_index=True, use_container_width=True)
    rm = st.multiselect("Beta-Status entfernen bei", list(beta), format_func=lambda t: names.get(t, beta[t].get("name", t)))
    if st.button("Beta-Status entfernen", disabled=not rm):
        for t in rm:
            remove_beta(t)
        st.rerun()


def admin_coupon_panel():
    st.subheader("🎟️ Gutscheine & Partner-Codes")
    st.caption("**Prozent-Code**: X % Rabatt auf den Warenkorb (ideal für Partner). **Wert-Gutschein**: festes Guthaben, z. B. 19,99 €. "
               "Deckt er den ganzen Warenkorb, wird ohne Tip direkt freigeschaltet. Restguthaben bleibt für den nächsten Kauf erhalten.")
    cps = {k: v for k, v in (db.reference("shop/coupons").get() or {}).items() if isinstance(v, dict)}
    if cps:
        def wert(v):
            return f"{float(v.get('amount') or 0):.2f} € (Rest {float(v.get('balance') or 0):.2f} €)" if v.get("type") == "amount" else f"{v.get('percent')} %"
        cdf = pd.DataFrame([{"Code": k, "Typ": "Wert" if v.get("type") == "amount" else "Prozent", "Wert": wert(v), "Partner/Notiz": v.get("partner", ""),
                             "Benutzt": int(v.get("uses") or 0), "Limit": int(v.get("max_uses") or 0) or "∞", "Läuft ab": v.get("expires") or "–",
                             "Umsatz €": round(float(v.get("revenue") or 0), 2), "Aktiv": v.get("active", True)} for k, v in cps.items()])
        st.dataframe(cdf, hide_index=True, use_container_width=True)
        part = cdf[cdf["Partner/Notiz"] != ""].groupby("Partner/Notiz")[["Benutzt", "Umsatz €"]].sum()
        if not part.empty:
            st.markdown("**Partner-Übersicht**")
            st.dataframe(part, use_container_width=True)
    pick = st.selectbox("Code bearbeiten", ["➕ Neuer Code"] + list(cps))
    new, cur = pick.startswith("➕"), cps.get(pick, {})
    amt_mode = st.radio("Typ", ["Prozent-Rabatt", "Wert-Gutschein (€)"], index=1 if cur.get("type") == "amount" else 0,
                        horizontal=True, key=f"ctype_{pick}") != "Prozent-Rabatt"
    with st.form("coupon"):
        code = st.text_input("Code (A-Z, 0-9, - _). Leer = automatisch", value="" if new else pick, disabled=not new)
        partner = st.text_input("Partner / Notiz (optional)", value=cur.get("partner", ""))
        if amt_mode:
            val = st.number_input("Wert in €", 0.5, 1000.0, float(cur.get("amount") or 19.99), 0.5)
            bal = st.number_input("Restguthaben in €", 0.0, 1000.0, float(cur.get("balance", val) if not new else val), 0.5,
                                  help="Bei neuen Gutscheinen = Wert. Bei bestehenden: aktueller Rest.")
        else:
            val = st.number_input("Rabatt in %", 1, 90, int(cur.get("percent") or 10))
        mx = st.number_input("Max. Benutzungen (0 = unbegrenzt)", 0, 100000, int(cur.get("max_uses") or 0))
        exp = st.text_input("Läuft ab am (JJJJ-MM-TT, leer = nie)", value=cur.get("expires", ""))
        act = st.checkbox("Aktiv", value=cur.get("active", True))
        if st.form_submit_button("💾 Speichern"):
            key = (code if new else pick).strip().upper()
            if new and not key:
                base = "".join(ch for ch in partner.upper() if ch.isalnum())[:8]
                key = f"{base or ('GUT' if amt_mode else 'SDX')}{secrets.token_hex(2).upper()}" if amt_mode else f"{base or 'SDX'}{int(val)}"
            try:
                if exp.strip():
                    date.fromisoformat(exp.strip())
                bad = not key.replace("-", "").replace("_", "").isalnum()
            except ValueError:
                bad = True
            if bad:
                st.error("Code oder Datum ungültig (Datum: JJJJ-MM-TT).")
            elif new and key in cps:
                st.error(f"Den Code {key} gibt es schon.")
            else:
                d = {"type": "amount" if amt_mode else "percent", "partner": partner.strip(), "max_uses": int(mx), "expires": exp.strip(),
                     "active": act, "uses": int(cur.get("uses") or 0), "revenue": float(cur.get("revenue") or 0)}
                d.update({"amount": float(val), "balance": float(bal)} if amt_mode else {"percent": int(val)})
                db.reference(f"shop/coupons/{key}").update(d)
                st.success(f"Gespeichert: {key}")
                st.rerun()
    if not new and st.button("🗑️ Code löschen"):
        db.reference(f"shop/coupons/{pick}").delete()
        st.rerun()
, '[', ']', and '/' in child keys.
    Hex encoding is deterministic and uses only safe characters.
    """
    return "f_" + str(feature).encode("utf-8").hex()


def decode_feature_db_key(key):
    """Read both the current Firebase-safe key format and legacy plain keys."""
    value = str(key or "")
    if value in FEATURE_LABELS:
        return value
    if value.startswith("f_"):
        try:
            decoded = bytes.fromhex(value[2:]).decode("utf-8")
            if decoded in FEATURE_LABELS:
                return decoded
        except (ValueError, UnicodeDecodeError):
            pass
    return value


def feature_entitlement_records(tid):
    """Return entitlement records keyed by their logical feature IDs."""
    if not tid:
        return {}
    raw = db.reference(f"shop/entitlements/{tid}").get() or {}
    records = {}
    if isinstance(raw, dict):
        for key, record in raw.items():
            feature = decode_feature_db_key(key)
            if feature in FEATURE_LABELS and isinstance(record, dict):
                records[feature] = record
    return records


GAME_FEATURES = {
    "arena": ["game.arena"], "mining": ["game.mining"], "hilo": ["game.hilo"],
    "slot": ["game.slot"], "megaslot": ["game.megaslot"], "fishing": ["game.fishing"],
    "farming": ["game.farming"], "race": ["game.race"],
    "steal": ["heist.pickpocket"], "raffel": ["legacy.raffel"],
    "gambel": ["legacy.gambel"], "raffle": ["legacy.raffle"],
}
FEATURE_GAMES = {feature: game for game, features in GAME_FEATURES.items() for feature in features}
GAME_FEATURES_ALL = ["game.arena", "game.mining", "game.hilo", "game.slot", "game.megaslot", "game.fishing", "game.farming", "game.race"]
HEIST_FEATURES = ["heist.bank", "heist.train", "heist.treasure", "heist.casino", "heist.jail", "heist.breakout", "heist.gangs", "heist.safecracker", "heist.pickpocket"]
PROGRESSION_FEATURES = ["progress.daily_quests", "progress.weekly_quests", "progress.achievements", "progress.pets", "progress.album", "progress.levels", "progress.daily_rewards"]
PANEL_PLUS_FEATURES = ["panel.duels", "panel.lottery", "panel.scratch_cards", "panel.savings", "panel.store_plus"]
DURATION_OPTIONS = ((1, "1 Monat"), (3, "3 Monate"), (6, "6 Monate"), (12, "12 Monate"), (0, "Lifetime"))
LICENSE_DURATION_OPTIONS = ((-7, "7 Tage"), (1, "1 Monat"), (3, "3 Monate"), (6, "6 Monate"), (12, "1 Jahr"), (0, "Lifetime"))


def _license_duration_prices(lifetime_price):
    """Leitet feste Lizenzpreise anteilig aus dem Lifetime-Grundpreis ab."""
    base = Decimal(str(lifetime_price)).quantize(Decimal("0.01"))
    factors = {"7d": "0.10", "1": "0.20", "3": "0.35", "6": "0.55", "12": "0.80"}
    prices = {key: str((base * Decimal(factor)).quantize(Decimal("0.01"), rounding="ROUND_DOWN"))
              for key, factor in factors.items()}
    prices["lifetime"] = str(base)
    return prices

PRODUCT_CATALOG = {
    "arena": {"name": "2D-Viewer-Arena", "desc": DESC["arena"], "kind": "game", "product_type": "single_game", "games": ["arena"], "features": GAME_FEATURES["arena"], "sort": 10},
    "mining": {"name": "Minen", "desc": DESC["mining"], "kind": "game", "product_type": "single_game", "games": ["mining"], "features": GAME_FEATURES["mining"], "sort": 20},
    "hilo": {"name": "Hi-Lo", "desc": DESC["hilo"], "kind": "game", "product_type": "single_game", "games": ["hilo"], "features": GAME_FEATURES["hilo"], "sort": 30},
    "slot": {"name": "Slot Machine", "desc": DESC["slot"], "kind": "game", "product_type": "single_game", "games": ["slot"], "features": GAME_FEATURES["slot"], "sort": 40},
    "megaslot": {"name": "Mega Slot", "desc": DESC["megaslot"], "kind": "game", "product_type": "single_game", "games": ["megaslot"], "features": GAME_FEATURES["megaslot"], "sort": 50},
    "fishing": {"name": "Angel Game", "desc": DESC["fishing"], "kind": "game", "product_type": "single_game", "games": ["fishing"], "features": GAME_FEATURES["fishing"], "sort": 60},
    "farming": {"name": "Farm Game", "desc": DESC["farming"], "kind": "game", "product_type": "single_game", "games": ["farming"], "features": GAME_FEATURES["farming"], "sort": 70},
    "race": {"name": "Sim Racing", "desc": DESC["race"], "kind": "game", "product_type": "single_game", "games": ["race"], "features": GAME_FEATURES["race"], "sort": 80},
    "pack_casino": {"name": "🎰 Casino-Paket", "desc": "Slot Machine, Mega Slot und Hi-Lo.", "kind": "pack", "product_type": "game_bundle", "games": ["slot", "megaslot", "hilo"], "features": ["game.slot", "game.megaslot", "game.hilo"], "sort": 110},
    "pack_abenteuer": {"name": "🌾 Abenteuer-Paket", "desc": "Minen, Angeln und Farm.", "kind": "pack", "product_type": "game_bundle", "games": ["mining", "fishing", "farming"], "features": ["game.mining", "game.fishing", "game.farming"], "sort": 120},
    "pack_action": {"name": "⚔️ Action & Competition", "desc": "2D-Viewer-Arena und Sim Racing.", "kind": "pack", "product_type": "game_bundle", "games": ["arena", "race"], "features": ["game.arena", "game.race"], "sort": 130},
    "bundle_heist": {"name": "🏦 Heist & Gefängnis", "desc": "Crime- und Community-Spiele inklusive Bank Heist, Zug-Überfall, Schatzkarte, Gefängnis, Ausbruch, Banden, Safe-Knacker und Taschenraub.", "kind": "pack", "product_type": "community_bundle", "games": ["steal"], "features": HEIST_FEATURES, "sort": 210},
    "bundle_progression": {"name": "🏆 Community Progression", "desc": "Quests, Erfolge, Haustiere, Sammelalbum und dauerhafter Zuschauerfortschritt.", "kind": "pack", "product_type": "community_bundle", "games": [], "features": PROGRESSION_FEATURES, "sort": 220},
    "premium_viewer_panel": {"name": "🌐 Zuschauer-Panel Plus", "desc": "Premium-Erweiterungen für das kostenlose Zuschauer-Panel: Duelle, Lotterie, Rubbellose und Sparkonto.", "kind": "pack", "product_type": "premium", "games": [], "features": PANEL_PLUS_FEATURES, "sort": 230},
    "license_silver": {"name": "🥈 StreamDex SILBER", "desc": "Lizenz mit wählbarer Laufzeit und Community-Währung, Standard-Overlays, Browserquellen, Live-Alerts, Kanalpunkte-Medien, Basis-Mod-Panel, Zahlenraten, Social Media Rotator, Digital Printer, Credits-Design, eigenen Countern, Watchtime und Raffle.", "kind": "pack", "product_type": "platform_license", "games": [], "features": ["currency.wallet", "currency.passive", "currency.follow", "currency.sub", "currency.bits", "currency.gift", "overlay.standard", "overlay.browser_sources", "alerts.live", "channel_points.media", "panel.mod_basic", "game.number_guess", "overlay.social_rotator", "overlay.digital_printer", "twitch.credits_design", "twitch.custom_counters", "twitch.watchtime", "legacy.raffle"], "sort": 240, "price": 29.99, "duration_prices": _license_duration_prices(29.99)},
    "license_gold": {"name": "🥇 StreamDex GOLD", "desc": "Alles aus SILBER plus Stempeluhr, Raid-Greeter, Zuschauer-Panel, Store, DBD-Wunschliste, Ultimate Level Card, temporäre VIPs, Subathon, 24-Stunden-Stream sowie Heist & Gefängnis, Wunschlisten, Turnier, Spielen mit Zuschauern, Snowball Royale, Bingo, Duck Race und Kill Challenge.", "kind": "pack", "product_type": "platform_license", "games": [], "features": ["currency.wallet", "currency.passive", "currency.follow", "currency.sub", "currency.bits", "currency.gift", "overlay.standard", "overlay.browser_sources", "alerts.live", "channel_points.media", "panel.mod_basic", "game.number_guess", "overlay.social_rotator", "overlay.digital_printer", "twitch.credits_design", "twitch.custom_counters", "twitch.watchtime", "legacy.raffle", "tool.stopwatch", "tool.raid_greeter", "panel.viewer_basic", "store.standard", "dbd.wishlist", "overlay.ultimate_level_card", "twitch.temporary_vips", "twitch.subathon", "twitch.stream24", "heist.bank", "heist.train", "heist.treasure", "heist.casino", "heist.jail", "heist.breakout", "heist.gangs", "heist.safecracker", "heist.pickpocket", "chat.wishlist", "chat.tournament", "chat.viewer_games", "chat.snowball_royale", "chat.bingo", "chat.duck_race", "chat.kill_challenge"], "sort": 250, "price": 59.99, "duration_prices": _license_duration_prices(59.99)},
    "bundle_ultimate": {"name": "👑 StreamDex Ultimate", "desc": "Alle kostenpflichtigen Games und Community-Systeme.", "kind": "pack", "product_type": "ultimate", "games": ["arena", "mining", "hilo", "slot", "megaslot", "fishing", "farming", "race", "steal"], "features": GAME_FEATURES_ALL + HEIST_FEATURES + PROGRESSION_FEATURES + PANEL_PLUS_FEATURES, "sort": 300},
}


def default_items(games):
    """Create the v6 catalogue. Offers remain disabled until the admin sets term prices."""
    items = {}
    for item_id, spec in PRODUCT_CATALOG.items():
        product_games = [key for key in spec.get("games", []) if key in games]
        if spec["kind"] == "game" and not product_games:
            continue
        items[item_id] = {
            "kind": spec["kind"], "product_type": spec["product_type"],
            "name": spec["name"], "desc": spec["desc"], "price": float(spec.get("price", 0.50)),
            "games": product_games, "features": list(spec["features"]),
            "active": False, "sort": spec["sort"], "download_url": "",
            "duration_prices": dict(spec.get("duration_prices", {})),
            "pricing_required": not bool(spec.get("duration_prices")),
        }
    return items


def _item_access_keys(item):
    if not isinstance(item, dict):
        return set()
    features = item.get("features")
    if isinstance(features, list) and features:
        return {str(key) for key in features if str(key) in FEATURE_LABELS}
    return {feature for game in item.get("games", []) for feature in GAME_FEATURES.get(str(game), [])}


def _legacy_order_license_tier(order):
    """Recognize old platform-license orders whose only product field is item_name.

    The legacy dashboard order list used rows like "🥈 StreamDex SILBER" and
    "🥇 StreamDex GOLD". The buyer field "name" is intentionally not inspected:
    it contains the Twitch username, not the purchased product.
    """
    if not isinstance(order, dict):
        return None

    values = []
    for key in ("item_name", "product_name", "product_id", "product", "item", "sku"):
        value = order.get(key)
        if isinstance(value, (str, int)):
            values.append(str(value))

    raw_items = order.get("items")
    if isinstance(raw_items, list):
        for value in raw_items:
            if isinstance(value, dict):
                for key in ("product_id", "id", "name", "item_name", "sku"):
                    item_value = value.get(key)
                    if isinstance(item_value, (str, int)):
                        values.append(str(item_value))
            elif isinstance(value, (str, int)):
                values.append(str(value))

    normalized = [
        re.sub(r"[^a-z0-9]+", " ", value.casefold()).strip()
        for value in values
    ]
    text = " | ".join(normalized)

    gold = (
        "license gold" in text
        or "streamdex gold" in text
        or "gold license" in text
        or any(value == "gold" for value in normalized)
    )
    if gold:
        return "GOLD"

    silver = (
        "license silver" in text
        or "license silber" in text
        or "streamdex silver" in text
        or "streamdex silber" in text
        or "silver license" in text
        or "silber lizenz" in text
        or any(value in {"silver", "silber"} for value in normalized)
    )
    return "SILBER" if silver else None


def _order_access_features(order):
    raw = order.get("features")
    resolved = {str(key) for key in raw if str(key) in FEATURE_LABELS} if isinstance(raw, list) else set()
    if not resolved:
        resolved = {feature for game in order.get("games", []) for feature in GAME_FEATURES.get(str(game), [])}
    if not resolved:
        for product_id in order.get("items", []) if isinstance(order.get("items"), list) else []:
            if isinstance(product_id, dict):
                product_id = product_id.get("product_id") or product_id.get("id") or product_id.get("sku")
            resolved.update(PRODUCT_CATALOG.get(str(product_id), {}).get("features", []))

    # Old paid platform orders often contain only item_name, price, status and ts.
    # Restore the complete package rather than treating those orders as empty.
    legacy_tier = _legacy_order_license_tier(order)
    if legacy_tier == "SILBER":
        resolved.update(SILVER_FEATURES)
    elif legacy_tier == "GOLD":
        resolved.update(GOLD_FEATURES)
    return resolved


def _license_grant_duration_label(grant):
    """Readable duration stored in an order's immutable license grant."""
    if not isinstance(grant, dict):
        return "Nicht hinterlegt"
    try:
        days = int(grant.get("duration_days") or 0)
        months = int(grant.get("duration_months") or 0)
    except (TypeError, ValueError):
        return "Ungültige Laufzeit"
    if days == 7 and months == 0:
        return "7 Tage"
    if days == 0 and months == 0:
        return "Lifetime"
    if days == 0 and months == 1:
        return "1 Monat"
    if days == 0 and months == 3:
        return "3 Monate"
    if days == 0 and months == 6:
        return "6 Monate"
    if days == 0 and months == 12:
        return "1 Jahr"
    return "Ungültige Laufzeit"


def _order_duration_label(order):
    """Combine the stored durations for all products in an order without guessing."""
    if not isinstance(order, dict):
        return "Nicht hinterlegt"
    grants = order.get("licenses")
    if isinstance(grants, list) and grants:
        labels = [_license_grant_duration_label(grant) for grant in grants]
        return " + ".join(labels)
    # Legacy records may have explicit top-level duration fields.
    if "duration_days" in order or "duration_months" in order:
        return _license_grant_duration_label({
            "duration_days": order.get("duration_days", 0),
            "duration_months": order.get("duration_months", 0),
        })
    # Never infer Lifetime only because an old row omitted its duration.
    return "Laufzeit nicht gespeichert"


def _add_calendar_months_ms(timestamp_ms, months):
    dt = datetime.fromtimestamp(int(timestamp_ms) / 1000, tz=timezone.utc)
    index = dt.month - 1 + int(months)
    year, month = dt.year + index // 12, index % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return int(dt.replace(year=year, month=month, day=day).timestamp() * 1000)


def active_features(tid, now_ms=None, include_free_week=True):
    """Return active paid rights plus currently active admin Free Week rights."""
    if not tid:
        return set()
    now_ms = int(now_ms if now_ms is not None else time.time() * 1000)
    records = db.reference(f"shop/entitlements/{tid}").get() or {}
    active = set()
    if isinstance(records, dict):
        for feature, record in records.items():
            if feature not in FEATURE_LABELS or not isinstance(record, dict) or record.get("active") is False:
                continue
            if record.get("license_type") == "lifetime":
                active.add(feature)
                continue
            try:
                expiry = int(record.get("expires_at_ms") or 0)
            except (TypeError, ValueError):
                expiry = 0
            if expiry > now_ms:
                active.add(feature)
    if include_free_week:
        free = db.reference("shop/free_week").get() or {}
        if isinstance(free, dict) and free.get("enabled") is True:
            try:
                start, end = int(free.get("starts_at_ms") or 0), int(free.get("ends_at_ms") or 0)
            except (TypeError, ValueError):
                start, end = 0, 0
            if start <= now_ms < end and end > start:
                # A temporary package trial grants features, never a purchased entitlement.
                free_tier = str(free.get("license_tier") or "").upper()
                if free_tier == "SILBER":
                    active.update(SILVER_FEATURES)
                elif free_tier == "GOLD":
                    active.update(GOLD_FEATURES)
                active.update(str(k) for k in free.get("features", []) if str(k) in FEATURE_LABELS)
                for game in free.get("games", []) if isinstance(free.get("games"), list) else []:
                    active.update(GAME_FEATURES.get(str(game), []))
                for product in free.get("products", []) if isinstance(free.get("products"), list) else []:
                    active.update(PRODUCT_CATALOG.get(str(product), {}).get("features", []))
    return active


def _normalize_order_grant_duration(grant, force_lifetime=False):
    """Accept the stored 7-day, month and Lifetime formats used by shop versions."""
    if force_lifetime:
        return 0, 0

    def parse(value, unit):
        if value is None or value == "":
            return 0, 0
        text = str(value).strip().casefold()
        compact = re.sub(r"[^a-z0-9]+", "", text)
        if compact in {"7tage", "7tag", "7days", "7day", "7d"}:
            return 0, 7
        if compact in {"lifetime", "lebenslang", "unbegrenzt", "dauerhaft"}:
            return 0, 0
        month_labels = {
            "1monat": 1, "1monate": 1, "1month": 1,
            "3monate": 3, "3months": 3,
            "6monate": 6, "6months": 6,
            "12monate": 12, "12months": 12,
            "1jahr": 12, "1year": 12,
        }
        if compact in month_labels:
            return month_labels[compact], 0
        try:
            number = int(value)
        except (TypeError, ValueError):
            raise ValueError(f"Ungültiger Laufzeitwert ({unit}).")
        if number == -7 or (number == 7 and unit == "Monate"):
            # -7 is the current shop sentinel; some older voucher orders stored
            # the same seven-day term as a positive 7 in duration_months.
            return 0, 7
        if unit in {"days", "Tage"}:
            return 0, number
        return number, 0

    raw_months = grant.get("duration_months", 0)
    raw_days = grant.get("duration_days", 0)
    months_from_field, days_from_months = parse(raw_months, "Monate")
    months_from_days, days_from_field = parse(raw_days, "Tage")
    months = months_from_field + months_from_days
    days = days_from_months + days_from_field

    # Manche ältere Gutscheinbestellungen speicherten die Laufzeit als Text.
    text_term = (
        grant.get("duration") or grant.get("duration_label")
        or grant.get("term") or grant.get("laufzeit") or ""
    )
    if text_term:
        text_months, text_days = parse(text_term, "Laufzeit")
        if text_days:
            days = text_days
            months = 0
        elif text_months:
            months = text_months
            days = 0
        elif str(text_term).strip().casefold() in {"lifetime", "lebenslang", "unbegrenzt", "dauerhaft"}:
            months = days = 0

    if days not in {0, 7} or (days and months != 0) or months not in {0, 1, 3, 6, 12}:
        raise ValueError("Erlaubte Laufzeiten sind 7 Tage, 1, 3, 6 oder 12 Monate sowie Lifetime.")
    return months, days


def _apply_order_license(order, order_code, force_lifetime=False):
    """Persist a license snapshot and aggregate per-feature active entitlements.

    A paid order is fulfilled by its paid status and recorded grant, never by its
    price. This also applies to 100%-coupon orders with a final amount of 0.00 EUR.
    """
    tid = str(order.get("tid") or "").strip()
    code = str(order_code or "").strip().upper()
    if not tid or not code or "/" in tid or "/" in code:
        raise ValueError("Für diese Bestellung fehlt eine gültige Konto- oder Bestellkennung.")
    grants = order.get("licenses") if isinstance(order.get("licenses"), list) else []
    if not grants:
        grants = [{
            "product_id": "legacy",
            "features": sorted(_order_access_features(order)),
            "games": list(order.get("games", [])) if isinstance(order.get("games"), list) else [],
            "duration_months": 0 if force_lifetime else order.get("duration_months", 0),
            "duration_days": 0 if force_lifetime else order.get("duration_days", 0),
        }]
    normalized = []
    for index, grant in enumerate(grants):
        if not isinstance(grant, dict):
            continue
        features = {str(k) for k in grant.get("features", []) if str(k) in FEATURE_LABELS}
        if not features:
            continue
        months, days = _normalize_order_grant_duration(grant, force_lifetime=force_lifetime)
        normalized.append({"product_id": str(grant.get("product_id") or index), "features": sorted(features),
                           "games": [str(g) for g in grant.get("games", []) if str(g) in GAME_FEATURES],
                           "duration_months": months, "duration_days": days})
    if not normalized:
        return set()
    license_ref = db.reference(f"shop/licenses/{tid}/{code}")
    payload = {"order_id": code, "name": str(order.get("name") or ""),
               "grants": normalized, "created_at_ms": int(time.time() * 1000)}

    # The paid shop order is the source of truth. Refresh the snapshot's grant
    # shape on repair instead of reusing a stale/partially written old snapshot.
    def save_snapshot(current):
        current = dict(current) if isinstance(current, dict) else {}
        current.update(order_id=code, name=payload["name"], grants=normalized)
        current.setdefault("created_at_ms", payload["created_at_ms"])
        return current

    license_ref.transaction(save_snapshot)
    saved = license_ref.get() or payload
    result = set()
    for index, grant in enumerate(normalized):
        months = int(grant.get("duration_months") or 0)
        days = int(grant.get("duration_days") or 0)
        source_id = f"{code}:{grant.get('product_id') or index}"
        created = int(saved.get("created_at_ms") or time.time() * 1000)
        for feature in {str(k) for k in grant.get("features", []) if str(k) in FEATURE_LABELS}:
            result.add(feature)
            ref = db.reference(f"shop/entitlements/{tid}/{feature}")
            def merge(current, months=months, days=days, source_id=source_id, created=created):
                current = dict(current) if isinstance(current, dict) else {}
                sources = current.get("source_orders")
                sources = dict(sources) if isinstance(sources, dict) else {}
                if sources.get(source_id):
                    return current
                now = int(time.time() * 1000)
                if current.get("license_type") == "lifetime" or (months == 0 and days == 0):
                    current.update(active=True, license_type="lifetime",
                                   starts_at_ms=min(int(current.get("starts_at_ms") or created), created),
                                   expires_at_ms=None)
                else:
                    try:
                        old_expiry = int(current.get("expires_at_ms") or 0)
                    except (TypeError, ValueError):
                        old_expiry = 0
                    start = max(now, old_expiry)
                    expiry = start + days * 24 * 60 * 60 * 1000 if days else _add_calendar_months_ms(start, months)
                    current.update(active=True, license_type="term", starts_at_ms=int(current.get("starts_at_ms") or start),
                                   expires_at_ms=expiry)
                sources[source_id] = True
                current["source_orders"] = sources
                current["updated_at_ms"] = now
                return current
            ref.transaction(merge)
            # Mirror the effective feature record below the existing per-streamer
            # flags node as a fallback for app deployments with narrower Firebase rules.
            mirror_record = ref.get() or {}
            db.reference(f"game_flags/streamers/{tid}/_features/{feature}").set(mirror_record)
    # Lifetime records are mirrored for compatibility with pre-v6 app builds only.
    for grant in normalized:
        if int(grant.get("duration_months") or 0) == 0 and int(grant.get("duration_days") or 0) == 0:
            for game in grant.get("games", []):
                db.reference(f"game_flags/streamers/{tid}/{game}").set(True)
            for feature in grant.get("features", []):
                game = FEATURE_GAMES.get(feature)
                if game:
                    db.reference(f"game_flags/streamers/{tid}/{game}").set(True)
    _sync_tour_skip_license_access(tid)
    return result


def migrate_legacy_paid_orders(tid):
    """Import historical paid purchases as Lifetime, remove Beta/manual unlocks, and keep only Lifetime legacy flags."""
    tid = str(tid or "").strip()
    if not tid:
        return 0
    # v6.1 deliberately uses a fresh marker: v6 may already have marked this
    # account complete before legacy item_name-only license orders were understood.
    marker = db.reference(f"shop/migrations/v6_1/legacy_orders/{tid}")
    if marker.get():
        return 0

    orders = db.reference("shop/orders").get() or {}
    imported = 0
    if isinstance(orders, dict):
        for order_id, order in orders.items():
            if not isinstance(order, dict) or order.get("status") != "paid" or str(order.get("tid") or "") != tid:
                continue
            if order.get("item") == "tourskip":
                continue
            if isinstance(order.get("licenses"), list):
                # v6 purchase: repair a partially completed fulfilment if necessary.
                _apply_order_license(order, str(order_id))
                continue
            if not _order_access_features(order):
                continue
            _apply_order_license(order, str(order_id), force_lifetime=True)
            imported += 1

    entitlements = db.reference(f"shop/entitlements/{tid}").get() or {}
    lifetime_features = {
        str(feature) for feature, record in (entitlements.items() if isinstance(entitlements, dict) else [])
        if isinstance(record, dict) and record.get("license_type") == "lifetime"
        and record.get("active") is not False
    }
    lifetime_games = {
        FEATURE_GAMES[feature] for feature in lifetime_features if feature in FEATURE_GAMES
    }
    flags_ref = db.reference(f"game_flags/streamers/{tid}")
    old_flags = flags_ref.get() or {}
    if isinstance(old_flags, dict):
        for game in GAME_FEATURES:
            if game in lifetime_games:
                flags_ref.child(game).set(True)
            else:
                flags_ref.child(game).delete()

    # A Beta invitation is not a purchase and must not survive the v6 migration.
    db.reference(f"shop/beta/{tid}").delete()
    marker.set({
        "completed_at_ms": int(time.time() * 1000),
        "imported_orders": imported,
        "lifetime_features": sorted(lifetime_features),
    })
    return imported

def migrate_all_legacy_paid_orders():
    """One-time v6 migration for every account with an existing paid order."""
    # Re-run the compatibility scan once after the legacy item_name resolver was
    # introduced. The old v6 marker must not suppress this repair pass.
    marker = db.reference("shop/migrations/v6_1/global_complete")
    if marker.get():
        return 0
    orders = db.reference("shop/orders").get() or {}
    accounts = {
        str(order.get("tid") or "").strip()
        for order in orders.values()
        if isinstance(order, dict) and order.get("status") == "paid"
        and order.get("item") != "tourskip" and str(order.get("tid") or "").strip()
    } if isinstance(orders, dict) else set()
    # Beta-only users also need the v6 cleanup even when they never bought anything.
    beta_records = db.reference("shop/beta").get() or {}
    if isinstance(beta_records, dict):
        accounts.update(str(tid).strip() for tid in beta_records if str(tid).strip())
    # Also clean per-streamer legacy switches that were set manually and are not tied to a beta record.
    old_streamer_flags = db.reference("game_flags/streamers").get() or {}
    if isinstance(old_streamer_flags, dict):
        accounts.update(str(tid).strip() for tid in old_streamer_flags if str(tid).strip())
    imported = 0
    for tid in sorted(accounts):
        imported += migrate_legacy_paid_orders(tid)
    marker.set({
        "completed_at_ms": int(time.time() * 1000),
        "accounts_checked": len(accounts),
        "orders_imported": imported,
    })
    return imported


def owned_features(tid):
    migrate_legacy_paid_orders(tid)
    _sync_tour_skip_license_access(tid)
    return active_features(tid)


def sync_paid_order_entitlements(tid):
    """Repair and mirror every paid order for exactly one Twitch account.

    This is deliberately independent of the one-time legacy migration marker:
    an admin can safely rerun it when an earlier licence write was incomplete.
    The immutable order/grant snapshot remains the source of truth.
    """
    tid = str(tid or "").strip()
    if not tid or not tid.isdigit():
        raise ValueError("Für die Lizenzübertragung wird eine gültige Twitch-ID benötigt.")

    orders = db.reference("shop/orders").get() or {}
    matched = synced = 0
    errors = []
    if isinstance(orders, dict):
        for order_id, order in orders.items():
            if (not isinstance(order, dict)
                    or str(order.get("status") or "").strip().lower() != "paid"
                    or str(order.get("tid") or "").strip() != tid
                    or order.get("item") == "tourskip"):
                continue
            matched += 1
            try:
                grants = order.get("licenses")
                if isinstance(grants, list) and grants:
                    # Current orders carry the exact selected term (including 7 days).
                    _apply_order_license(order, str(order_id))
                else:
                    # Legacy records may only carry item_name/features. Respect an
                    # explicit stored term; only truly undated legacy purchases use
                    # the historical lifetime migration rule.
                    if not _order_access_features(order):
                        continue
                    has_duration = "duration_days" in order or "duration_months" in order
                    _apply_order_license(order, str(order_id), force_lifetime=not has_duration)
                synced += 1
            except Exception as exc:
                detail = str(exc)[:160] if isinstance(exc, ValueError) else type(exc).__name__
                errors.append(f"{str(order_id)[:80]}: {detail}")

    # Ensure derived SILBER/GOLD side-rights are consistent after the repair.
    try:
        _sync_tour_skip_license_access(tid)
    except Exception as exc:
        errors.append(f"tour_skip: {type(exc).__name__}")

    return {"matched_orders": matched, "synced_orders": synced, "errors": errors}


# Zentrale Paket-Rechte: GOLD enthält alle SILBER-Rechte plus die exklusiven GOLD-Funktionen.
SILVER_FEATURES = frozenset(PRODUCT_CATALOG["license_silver"]["features"])
GOLD_FEATURES = frozenset(PRODUCT_CATALOG["license_gold"]["features"])
GOLD_ONLY_FEATURES = GOLD_FEATURES - SILVER_FEATURES


def license_tier(features):
    """Ermittelt FREE, SILBER oder GOLD ausschließlich anhand aktiver Lizenzrechte."""
    granted = set(features or ())
    if GOLD_FEATURES.issubset(granted):
        return "GOLD"
    if SILVER_FEATURES.issubset(granted):
        return "SILBER"
    return "FREE"


def feature_required_tier(feature):
    """Liefert die kleinste Lizenzstufe für ein Paket-Feature; None = kein Paket-Feature."""
    if feature in GOLD_ONLY_FEATURES:
        return "GOLD"
    if feature in SILVER_FEATURES:
        return "SILBER"
    return None


def _sync_tour_skip_license_access(tid):
    """SILBER/GOLD include the tour skip while paid rights are active; Free Week does not."""
    tid = str(tid or "").strip()
    if not tid or "/" in tid:
        return False

    paid_features = active_features(tid, include_free_week=False)
    tier = license_tier(paid_features)
    ref = db.reference(f"tour_skip/{tid}")
    current = ref.get()

    # A separately paid 2-Euro skip is permanent and must never be overwritten.
    if isinstance(current, dict) and current.get("source") == "payment":
        return True

    if tier in {"SILBER", "GOLD"}:
        required = GOLD_FEATURES if tier == "GOLD" else SILVER_FEATURES
        records = db.reference(f"shop/entitlements/{tid}").get() or {}
        expiries = []
        for feature in required:
            record = records.get(feature) if isinstance(records, dict) else None
            if isinstance(record, dict) and record.get("license_type") != "lifetime":
                try:
                    expiry = int(record.get("expires_at_ms") or 0)
                except (TypeError, ValueError):
                    expiry = 0
                if expiry:
                    expiries.append(expiry)
        expires_at_ms = min(expiries) if expiries else None
        if (not isinstance(current, dict) or current.get("source") != "license"
                or current.get("tier") != tier or current.get("expires_at_ms") != expires_at_ms):
            ref.set({
                "source": "license",
                "tier": tier,
                "expires_at_ms": expires_at_ms,
                "updated_at_ms": int(time.time() * 1000),
            })
        return True

    if isinstance(current, dict) and current.get("source") == "license":
        ref.delete()
    return False


def feature_is_unlocked(features, feature):
    return str(feature) in set(features or ())


def duration_price(item, months):
    prices = item.get("duration_prices") if isinstance(item.get("duration_prices"), dict) else {}
    months = int(months)
    key = "7d" if months == -7 else ("lifetime" if months == 0 else str(months))
    value = prices.get(key)
    if value in (None, ""):
        if item.get("pricing_required"):
            return None
        value = item.get("price")
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
        return amount if amount >= Decimal("0.50") else None
    except Exception:
        return None


def ensure_catalog_items(games):
    """Add v6 products without replacing the whole catalogue or clobbering concurrent admin edits."""
    root = db.reference("shop/items")
    stored = root.get() or {}
    stored = dict(stored) if isinstance(stored, dict) else {}
    for item_id, fresh in default_items(games).items():
        current = stored.get(item_id)
        if not isinstance(current, dict):
            root.child(item_id).set(fresh)
            stored[item_id] = fresh
            continue
        patch = {
            key: fresh[key]
            for key in ("kind", "product_type", "name", "desc", "games", "features", "sort")
        }
        if not isinstance(current.get("duration_prices"), dict):
            patch["duration_prices"] = {}
        if not (current.get("duration_prices") or {}):
            if fresh.get("product_type") == "platform_license":
                patch["duration_prices"] = dict(fresh.get("duration_prices", {}))
                patch["price"] = float(fresh.get("price", 0.50))
                patch["pricing_required"] = False
            else:
                patch["active"] = False
                patch["pricing_required"] = True
        if fresh.get("product_type") == "platform_license":
            current_prices = current.get("duration_prices")
            current_prices = dict(current_prices) if isinstance(current_prices, dict) else {}
            try:
                lifetime = Decimal(str(current_prices.get("lifetime") or fresh.get("price", 0.50)))
            except Exception:
                lifetime = Decimal(str(fresh.get("price", 0.50)))
            merged_prices = _license_duration_prices(lifetime)
            merged_prices.update(current_prices)
            merged_prices["lifetime"] = str(lifetime.quantize(Decimal("0.01")))
            if merged_prices != current_prices:
                patch["duration_prices"] = merged_prices
                patch["price"] = float(lifetime)
                patch["pricing_required"] = False
        root.child(item_id).update(patch)
        current = dict(current)
        current.update(patch)
        stored[item_id] = current
    for item_id, old in list(stored.items()):
        if item_id not in PRODUCT_CATALOG and isinstance(old, dict) and old.get("active", True):
            root.child(item_id).update({"active": False})
            old = dict(old)
            old["active"] = False
            stored[item_id] = old
    return stored


def _price(x):
    return str(Decimal(str(x)).quantize(Decimal("0.01")))


def _safe_download_url(value):
    """Accept only ordinary HTTPS download links; reject schemes like javascript: or file:."""
    url = str(value or "").strip()
    try:
        parsed = urlparse(url)
    except ValueError:
        return ""
    if parsed.scheme.lower() != "https" or not parsed.hostname or parsed.username or parsed.password:
        return ""
    return url


def _order_downloads(code, tid, items):
    """Return downloadable game modules only for a paid order belonging to the current Twitch account."""
    code = str(code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", code):
        return None, []
    order = db.reference(f"shop/orders/{code}").get()
    if not isinstance(order, dict) or order.get("status") != "paid" or str(order.get("tid") or "") != str(tid):
        return None, []

    ordered_games = set(order.get("games", [])) if isinstance(order.get("games"), list) else set()
    links = []
    for game in sorted(ordered_games):
        product = next(
            (item for item in items.values()
             if item.get("kind", "game") == "game" and game in item.get("games", [])),
            None,
        )
        url = _safe_download_url(product.get("download_url")) if isinstance(product, dict) else ""
        if url:
            links.append({
                "game": game,
                "name": str(product.get("name") or game),
                "url": url,
            })
    return order, links


def _render_order_downloads(tid, items):
    """Order-code lookup for repeat downloads, scoped to the currently selected Twitch account."""
    expanded = bool(st.session_state.get("download_order_code"))
    with st.expander("📥 Gekaufte Game-Module herunterladen", expanded=expanded):
        st.caption("Du brauchst den Bestellcode und musst das zugehörige Twitch-Konto im Shop ausgewählt haben.")
        with st.form("shop_download_lookup"):
            candidate = st.text_input("Bestellcode", placeholder="z. B. SDX-ABC234", max_chars=10)
            submitted = st.form_submit_button("Downloads anzeigen")
        if submitted:
            order, _ = _order_downloads(candidate, tid, items)
            if order is None:
                st.error("Bestellung nicht gefunden, noch nicht bezahlt oder sie gehört zu einem anderen Twitch-Konto.")
            else:
                st.session_state["download_order_code"] = candidate.strip().upper()
                st.rerun()

        code = st.session_state.get("download_order_code")
        if code:
            order, links = _order_downloads(code, tid, items)
            if order is None:
                st.session_state.pop("download_order_code", None)
                st.warning("Der gespeicherte Download-Aufruf passt nicht zu diesem Konto. Gib deinen Bestellcode erneut ein.")
            elif not links:
                st.info("Die Bestellung ist bezahlt, aber für diese Games sind noch keine gültigen HTTPS-Download-Links hinterlegt. Bitte im Shop-Admin die Download-Links der einzelnen Games eintragen.")
            else:
                st.caption(f"Downloads für Bestellung **{code}** · {len(links)} Modul(e)")
                for link in links:
                    st.link_button(
                        f"⬇️ {link['name']} herunterladen",
                        link["url"],
                        use_container_width=True,
                    )


@st.cache_data(ttl=60, show_spinner=False)
def _presence():
    return db.reference("presence").get() or {}


def find_streamer(name):
    n = name.strip().lstrip("@").lower()
    for tid, p in _presence().items():
        if isinstance(p, dict) and str(p.get("twitch_username", "")).lower() == n:
            return tid, p
    return None, None


def load_items(active_only=True):
    items = db.reference("shop/items").get() or {}
    items = {k: v for k, v in items.items() if isinstance(v, dict) and (v.get("active", True) or not active_only)}
    return dict(sorted(items.items(), key=lambda kv: (kv[1].get("sort", 50), kv[1].get("name", ""))))


def shop_settings():
    return db.reference("shop/settings").get() or {}


def owned_games(tid, features=None):
    """Legacy game IDs derived only from purchase entitlements or an active Free Week."""
    granted = set(features) if features is not None else owned_features(tid)
    return {FEATURE_GAMES[feature] for feature in granted if feature in FEATURE_GAMES}


def _se():
    return {"Authorization": f"Bearer {st.secrets['streamelements']['jwt']}"}


def cart_view(cart, items, have, durations=None, have_features=None):
    """Drop products already wholly owned and overlapping products from the same cart."""
    durations = durations if isinstance(durations, dict) else {}
    have_features = set(have_features or ())
    ids = []
    for item_id in dict.fromkeys(cart):
        item = items.get(item_id)
        if not isinstance(item, dict):
            continue
        features = _item_access_keys(item)
        # Platform-Lizenzen bleiben kaufbar, auch wenn sie bereits aktiv sind:
        # der Streamer kann damit eine Laufzeit verlängern oder erneut erwerben.
        if features and features <= have_features and item.get("product_type") != "platform_license":
            continue
        ids.append(item_id)
    ids.sort(key=lambda item_id: -len(_item_access_keys(items[item_id])))
    kept, covered_features, covered_games = [], set(), set()
    for item_id in ids:
        item = items[item_id]
        features = _item_access_keys(item)
        if features and features <= covered_features:
            continue
        price = duration_price(item, int(durations.get(item_id, 0)))
        if price is None:
            continue
        kept.append(item_id)
        covered_features |= features
        covered_games |= set(item.get("games", []))
    total = sum(duration_price(items[item_id], int(durations.get(item_id, 0))) for item_id in kept)
    return kept, total, Decimal(0), covered_games

def validate_coupon(code):
    code = (code or "").strip().upper()
    c = db.reference(f"shop/coupons/{code}").get() if code and code.replace("-", "").replace("_", "").isalnum() else None
    if not isinstance(c, dict) or not c.get("active", True):
        return False, None, "Code ungültig."
    if c.get("expires") and str(c["expires"]) < date.today().isoformat():
        return False, None, "Dieser Code ist abgelaufen."
    if int(c.get("max_uses") or 0) and int(c.get("uses") or 0) >= int(c["max_uses"]):
        return False, None, "Dieser Code wurde schon zu oft benutzt."
    if c.get("type") == "amount" and float(c.get("balance") or 0) <= 0:
        return False, None, "Dieser Gutschein ist aufgebraucht."
    return True, dict(c, code=code), ""


def apply_coupon(total, c):
    """Prozent-Code: min. 0,50 € Restpreis. Wert-Gutschein: zieht Guthaben ab, darf bis 0 € gehen (dann kostenlos)."""
    if not c:
        return total, Decimal(0)
    if c.get("type") == "amount":
        d = min(Decimal(str(c.get("balance") or 0)).quantize(Decimal("0.01")), total)
        return total - d, d
    final = max(Decimal("0.50"), (total * (Decimal(100) - Decimal(str(c.get("percent", 0)))) / 100).quantize(Decimal("0.01")))
    return final, max(Decimal(0), total - final)


def release_credit(o):
    """Reserviertes Gutschein-Guthaben einer NICHT bezahlten Bestellung zurückbuchen."""
    if o.get("coupon_type") == "amount" and o.get("status") != "paid" and o.get("coupon"):
        d = float(o.get("discount") or 0)
        if d > 0:
            db.reference(f"shop/coupons/{o['coupon']}").transaction(
                lambda c: dict(c, balance=round(float(c.get("balance") or 0) + d, 2)) if c else c)


def cancel_order(code):
    o = db.reference(f"shop/orders/{code}").get()
    if isinstance(o, dict) and o.get("status") == "pending":
        release_credit(o)
        db.reference(f"shop/orders/{code}").delete()


def create_cart_order(tid, name, ids, items, coupon="", gift=None, durations=None):
    code = "SDX-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
    durations = durations if isinstance(durations, dict) else {}
    games = sorted({g for i in ids for g in items[i].get("games", [])})
    licenses = []
    for item_id in ids:
        selected_duration = int(durations.get(item_id, 0))
        if selected_duration not in {-7, 0, 1, 3, 6, 12}:
            raise ValueError("Ungültige Laufzeit für ein Shop-Produkt.")
        price = duration_price(items[item_id], selected_duration)
        if price is None:
            raise ValueError(f"Für {items[item_id].get('name', item_id)} ist diese Laufzeit noch nicht konfiguriert.")
        licenses.append({
            "product_id": str(item_id),
            "features": sorted(_item_access_keys(items[item_id])),
            "games": list(items[item_id].get("games", [])),
            "duration_months": 0 if selected_duration == -7 else selected_duration,
            "duration_days": 7 if selected_duration == -7 else 0,
        })
    total = sum(duration_price(items[i], int(durations.get(i, 0))) for i in ids)
    ok, c, _ = validate_coupon(coupon) if coupon else (False, None, "")   # serverseitig neu geprüft
    final, disc = apply_coupon(total, c if ok else None)
    if ok and c.get("type") == "amount" and disc > 0:                      # Guthaben reservieren (atomar)
        def take(cur):
            if not cur or Decimal(str(cur.get("balance") or 0)) < disc:
                raise _Skip()
            return dict(cur, balance=round(float(Decimal(str(cur["balance"])) - disc), 2))
        try:
            db.reference(f"shop/coupons/{c['code']}").transaction(take)
        except _Skip:
            raise ValueError("Das Guthaben dieses Gutscheins reicht nicht mehr.")
    features = sorted({feature for grant in licenses for feature in grant["features"]})
    item_names = [
        f"{items[item_id]['name']} · {_license_grant_duration_label(grant)}"
        for item_id, grant in zip(ids, licenses)
    ]
    order = {"tid": tid, "name": name, "item": "cart", "item_name": " + ".join(item_names)[:200],
             "items": ids, "games": games, "features": features, "licenses": licenses,
             "price": _price(final), "gross": _price(total), "status": "pending", "ts": {".sv": "timestamp"}}
    if ok:
        order.update(coupon=c["code"], coupon_type=c.get("type", "percent"), partner=c.get("partner", ""), discount=_price(disc))
    if gift:
        order.update(gift_from=str(gift.get("from", ""))[:40], gift_msg=str(gift.get("msg", ""))[:100])
    db.reference(f"shop/orders/{code}").set(order)
    return code, _price(final)


def _find_tip(code, price):
    h = _se()
    api = "https://api.streamelements.com/kappa/v2"
    r = requests.get(f"{api}/channels/me", headers=h, timeout=15)
    r.raise_for_status()
    r = requests.get(f"{api}/tips/{r.json()['_id']}", params={"limit": 100}, headers=h, timeout=20)
    r.raise_for_status()
    cur = st.secrets["streamelements"].get("currency", "EUR").upper()
    for t in r.json().get("docs", []):
        d = t.get("donation") or {}
        if (code in str(d.get("message", "")).upper() and t.get("status", "success") == "success"
                and str(d.get("currency", "")).upper() == cur and Decimal(str(d.get("amount", 0))) >= Decimal(price)):
            return t
    return None


def fulfill(code, manual=False, payment_id=None):
    """Gibt (ok, Text) zurück. Ein Tip und eine Bestellung werden höchstens einmal verbucht."""
    order_code = str(code or "").strip().upper()
    ref = db.reference(f"shop/orders/{order_code}")
    order = ref.get()
    if not isinstance(order, dict):
        return False, "Unbekannter Bestellcode."
    if order.get("status") == "paid":
        try:
            _apply_order_license(order, order_code)
        except Exception as exc:
            print(f"[shop] Paid-order entitlement repair failed ({type(exc).__name__})")
            return False, "Die Zahlung ist bereits verbucht, aber die Lizenz konnte nicht vollständig aktualisiert werden. Bitte erneut prüfen oder den Support kontaktieren."
        return True, f"Bereits verbucht: **{order.get('item_name', order_code)}** für {order.get('name', '')}."
    tip_id = str(payment_id or "manuell") if manual else "manuell"
    if not manual:
        try:
            tip = _find_tip(order_code, order["price"])
        except Exception as e:
            return False, f"StreamElements-Abfrage fehlgeschlagen: {e}"
        if not tip:
            return False, "Noch keine passende Zahlung gefunden. Prüfe Betrag und Code in der Nachricht und versuche es in ein paar Sekunden erneut."
        tip_id = str(tip["_id"])

        def use(cur):
            if cur:
                # StreamElements-Tips können bereits unserem Bestellcode zugeordnet
                # sein, obwohl der vorherige Lauf vor dem Statuswechsel abgebrochen ist.
                # Dieselbe Bestellung darf dieselbe Tip-ID deshalb idempotent erneut nutzen;
                # eine andere Bestellung darf diese Zahlung weiterhin niemals übernehmen.
                existing_order = cur.get("order") if isinstance(cur, dict) else str(cur)
                if str(existing_order or "").upper() == order_code:
                    return cur
                raise _Skip()
            return order_code
        try:
            db.reference(f"shop/used_tips/{tip_id}").transaction(use)
        except _Skip:
            return False, "Diese Zahlung wurde schon einer anderen Bestellung zugeordnet."

    def claim(cur):
        if not cur or cur.get("status") != "pending":
            raise _Skip()
        return dict(cur, status="paid", tip_id=tip_id, paid_ts={".sv": "timestamp"})
    try:
        ref.transaction(claim)
    except _Skip:
        return False, "Die Bestellung wird gerade verarbeitet oder ist schon verbucht."
    if order.get("item") == "tourskip":
        db.reference(f"tour_skip/{order['tid']}").set({
            "order": order_code, "source": "payment", "ts": {".sv": "timestamp"}
        })
        return True, f"✅ Zahlung erhalten! Danke für deine Spende. Das Überspringen ist für **{order['name']}** freigeschaltet. Klicke in der App auf „Ich habe bezahlt – prüfen“."
    try:
        _apply_order_license(order, order_code)
    except Exception as exc:
        print(f"[shop] Entitlement write failed ({type(exc).__name__})")
        return False, "Zahlung erhalten, aber die Lizenz konnte nicht vollständig geschrieben werden. Bitte erneut prüfen oder den Support kontaktieren."
    if "gift_from" in order:
        try:
            db.reference(f"gifts/{order['tid']}/{order_code}").set({
                "from": order.get("gift_from", ""), "msg": order.get("gift_msg", ""),
                "items": order.get("item_name", ""), "ts": {".sv": "timestamp"},
            })
        except Exception:
            pass
    if order.get("coupon"):
        try:
            db.reference(f"shop/coupons/{order['coupon']}").transaction(
                lambda c: dict(c, uses=int(c.get("uses") or 0) + 1,
                               revenue=round(float(c.get("revenue") or 0) + float(order["price"]), 2)) if c else c
            )
        except Exception:
            pass
    return True, f"✅ Zahlung erhalten! **{order.get('item_name', order_code)}** ist für **{order.get('name', '')}** freigeschaltet (in der App nach ca. 1 Minute aktiv)."


CSS = """<style>
.block-container{max-width:1320px;padding-top:1.35rem;padding-bottom:3rem}
:root{--shop-purple:#8b5cf6;--shop-cyan:#22d3ee;--shop-line:rgba(148,163,184,.18);--shop-muted:#9aa8c7}
.sd-shop-hero{position:relative;overflow:hidden;border-radius:24px;padding:clamp(1.4rem,4vw,3rem);margin:0 0 1.4rem;color:#fff;
background:radial-gradient(ellipse at 88% 12%,rgba(34,211,238,.22),transparent 34%),radial-gradient(ellipse at 2% 100%,rgba(139,92,246,.26),transparent 40%),linear-gradient(125deg,#0e142b 0%,#161538 56%,#0d243b 100%);
border:1px solid rgba(167,139,250,.28);box-shadow:0 24px 60px rgba(3,7,18,.28),inset 0 1px 0 rgba(255,255,255,.06)}
.sd-shop-eyebrow{display:flex;align-items:center;gap:9px;font-size:.7rem;letter-spacing:.17em;text-transform:uppercase;font-weight:800;color:#c4b5fd}
.sd-shop-dot{width:8px;height:8px;background:#22d3ee;border-radius:50%;box-shadow:0 0 14px #22d3ee;display:inline-block}
.sd-shop-hero h1{font-size:clamp(2rem,4vw,3.25rem)!important;line-height:1.05!important;letter-spacing:-.055em!important;color:#fff!important;margin:.8rem 0 .7rem!important;padding:0!important}
.sd-shop-hero h1 span{background:linear-gradient(100deg,#c4b5fd,#67e8f9);-webkit-background-clip:text;background-clip:text;color:transparent}
.sd-shop-hero p{max-width:760px;color:#c2cce3;font-size:1rem;line-height:1.7;margin:0}
.sd-shop-hero-foot{display:flex;gap:8px;flex-wrap:wrap;margin-top:1.35rem}
.sd-shop-hero-foot span{padding:7px 11px;border-radius:999px;background:rgba(255,255,255,.055);border:1px solid rgba(203,213,225,.14);font-size:.76rem;color:#dbeafe;font-weight:700}
.sd-shop-section-title{display:flex;align-items:center;gap:10px;margin:.4rem 0 .25rem;font-size:1.12rem;font-weight:800;letter-spacing:-.02em}
.sd-shop-section-sub{color:var(--shop-muted);font-size:.86rem;margin:0 0 1rem}
.sd-shop-account{background:linear-gradient(135deg,rgba(20,28,52,.94),rgba(12,24,42,.92));border:1px solid var(--shop-line);border-radius:18px;padding:1rem 1.1rem;margin-bottom:1.15rem}
.sd-shop-account-tag{display:inline-flex;align-items:center;gap:7px;padding:5px 9px;border-radius:999px;background:rgba(34,197,94,.09);border:1px solid rgba(34,197,94,.23);color:#86efac;font-size:.72rem;font-weight:800}
.sd-shop-account-copy{color:#aab8d4;font-size:.82rem;line-height:1.55}
.sd-shop-step-row{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin:1.25rem 0}
.sd-shop-step{background:rgba(15,23,42,.62);border:1px solid var(--shop-line);border-radius:14px;padding:12px 13px}
.sd-shop-step b{display:block;font-size:.82rem;color:#edf2ff;margin-bottom:3px}
.sd-shop-step span{font-size:.74rem;line-height:1.45;color:#94a3c8}
.ct{font-size:1.14rem;font-weight:800;letter-spacing:-.02em;line-height:1.35;margin:.7rem 0 .3rem;color:#f4f5ff}
.cd{font-size:.84rem;line-height:1.6;color:#aab6d0;min-height:2.8em}
.sd-shop-card-top{display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap}
.sd-shop-kind{display:inline-block;padding:4px 9px;border-radius:999px;font-size:.66rem;letter-spacing:.1em;font-weight:900;text-transform:uppercase;background:rgba(139,92,246,.15);border:1px solid rgba(167,139,250,.27);color:#c4b5fd}
.sd-shop-kind.pack{background:rgba(34,211,238,.09);border-color:rgba(34,211,238,.25);color:#67e8f9}
.sd-shop-state{font-size:.7rem;color:#86efac;font-weight:800}
.sd-shop-icon{display:flex;align-items:center;justify-content:center;width:52px;height:52px;border-radius:16px;margin:.9rem 0 .55rem;
font-size:1.65rem;background:radial-gradient(circle at 35% 20%,rgba(196,181,253,.22),transparent 60%),linear-gradient(135deg,rgba(139,92,246,.18),rgba(34,211,238,.07));border:1px solid rgba(167,139,250,.23)}
.price{font-size:1.72rem;line-height:1.3;font-weight:900;letter-spacing:-.04em;color:#c4b5fd;margin:.8rem 0 .45rem}
.price .unit{font-size:.77rem;font-weight:600;letter-spacing:0;color:#9aa8c7}
.old{text-decoration:line-through;opacity:.58;font-size:.86rem;margin-left:.45rem;font-weight:500;color:#b9c3d9;letter-spacing:0}
.badge{display:inline-flex;align-items:center;gap:4px;background:rgba(34,197,94,.12);border:1px solid rgba(34,197,94,.22);color:#86efac;border-radius:999px;padding:4px 9px;font-size:.7rem;font-weight:800}
.badge.save{background:rgba(245,179,1,.1);border-color:rgba(245,179,1,.24);color:#fcd34d}
.chips{display:flex;gap:5px;flex-wrap:wrap;margin:.55rem 0}
.chips span{display:inline-block;background:rgba(255,255,255,.045);border:1px solid rgba(148,163,184,.14);border-radius:7px;padding:4px 7px;font-size:.68rem;color:#c7d2e8}
.sd-shop-price-row{display:flex;align-items:baseline;gap:6px;flex-wrap:wrap}
.sd-shop-filter-note{font-size:.75rem;color:#a6b5d2;margin:.15rem 0 .7rem}
.sd-shop-empty{border:1px dashed rgba(148,163,184,.28);background:rgba(15,23,42,.45);border-radius:15px;padding:1.1rem;color:#aab6d0;font-size:.86rem;line-height:1.6}
.sd-shop-cart-head{display:flex;align-items:center;justify-content:space-between;gap:8px;margin-bottom:.7rem}
.sd-shop-cart-count{display:inline-flex;align-items:center;justify-content:center;min-width:25px;height:25px;padding:0 7px;border-radius:99px;background:rgba(139,92,246,.18);border:1px solid rgba(167,139,250,.25);color:#ddd6fe;font-weight:800;font-size:.72rem}
.sd-shop-cart-line{padding:9px 0;border-bottom:1px solid rgba(148,163,184,.13)}
.sd-shop-total-label{font-size:.76rem;color:#9aa8c7;text-transform:uppercase;letter-spacing:.08em;font-weight:800}
.sd-shop-total{font-size:1.8rem;font-weight:900;letter-spacing:-.045em;color:#d8b4fe;margin:.1rem 0 .35rem}
.sd-shop-checkout-note{font-size:.75rem;line-height:1.55;color:#9eacc8}
.sd-shop-checkout-step{display:flex;gap:10px;align-items:flex-start;padding:10px 0;border-bottom:1px solid rgba(148,163,184,.12)}
.sd-shop-checkout-step b{display:block;font-size:.82rem;color:#eef2ff}
.sd-shop-checkout-step span{font-size:.76rem;color:#a5b4cf;line-height:1.5}
.sd-shop-checkout-num{flex:0 0 27px;height:27px;border-radius:9px;display:flex;align-items:center;justify-content:center;background:rgba(139,92,246,.16);border:1px solid rgba(167,139,250,.2);color:#ddd6fe;font-weight:900;font-size:.75rem}
.banner{background:linear-gradient(110deg,rgba(120,53,15,.24),rgba(245,158,11,.08));border:1px solid rgba(245,179,1,.3);color:#fde68a;border-radius:13px;padding:.8rem 1rem;margin:0 0 1.1rem}
div[data-testid="stVerticalBlockBorderWrapper"]{border-radius:17px}
.stButton>button,.stLinkButton>a,.stFormSubmitButton>button{border-radius:11px;font-weight:800}
.stButton>button[kind="primary"],.stFormSubmitButton>button[kind="primary"]{box-shadow:0 6px 19px rgba(139,92,246,.18)}
div[data-testid="stExpander"] details{background:rgba(12,18,37,.74);border:1px solid var(--shop-line);border-radius:13px}
.sd-shop-legal{font-size:.8rem;color:#9aa8c7;margin-top:.5rem}
@media(max-width:760px){.sd-shop-step-row{grid-template-columns:1fr}.sd-shop-hero{border-radius:18px}.sd-shop-account{padding:.8rem}.ct{font-size:1.02rem}}
</style>"""


def _add(i, months=0):
    cart = st.session_state.setdefault("cart", [])
    if i not in cart:
        cart.append(i)
    st.session_state.setdefault("cart_durations", {})[i] = int(months)


def _rm(i):
    st.session_state["cart"] = [x for x in st.session_state.get("cart", []) if x != i]
    st.session_state.setdefault("cart_durations", {}).pop(i, None)


def _card(iid, it, items, have, cart, have_features=None):
    games = it.get("games", [])
    features = _item_access_keys(it)
    have_features = set(have_features or ())
    pack = it.get("kind") == "pack"
    is_platform_license = it.get("product_type") == "platform_license"
    license_active = bool(features) and features <= have_features and is_platform_license
    # Aktive SILBER-/GOLD-Lizenzen bleiben auswählbar, damit alle Laufzeiten
    # sichtbar sind und eine Verlängerung direkt in den Warenkorb gelegt werden kann.
    owned = bool(features) and features <= have_features and not is_platform_license
    duration_options = LICENSE_DURATION_OPTIONS if is_platform_license else DURATION_OPTIONS
    configured = [(months, label, duration_price(it, months)) for months, label in duration_options]
    configured = [(m, label, price) for m, label, price in configured if price is not None]
    choices = [months for months, _, _ in configured]
    labels = {months: label for months, label, _ in configured}

    # Die angezeigte Summe folgt immer der aktuell gewählten Laufzeit.
    # Im Warenkorb gilt die dort gespeicherte Laufzeit, sonst die Auswahl der Produktkarte.
    selected_months = None
    selected_price = None
    if configured and not owned:
        if iid in cart:
            try:
                candidate = int(st.session_state.get("cart_durations", {}).get(iid, choices[0]))
            except (TypeError, ValueError):
                candidate = choices[0]
        else:
            widget_key = f"shop_duration_{iid}"
            raw_candidate = st.session_state.get(widget_key, choices[0])
            try:
                candidate = int(raw_candidate)
            except (TypeError, ValueError):
                candidate = choices[0]
            if candidate not in choices:
                # Veraltete Widget-Auswahlen abfangen, wenn ein Admin Laufzeiten ändert.
                st.session_state.pop(widget_key, None)
                candidate = choices[0]
        selected_months = candidate if candidate in choices else choices[0]
        selected_price = duration_price(it, selected_months)

    with st.container(border=True):
        label_map = {
            game: item.get("name", game)
            for item in items.values() if item.get("kind", "game") == "game"
            for game in item.get("games", [])
        }
        chips = ""
        if pack:
            chip_names = [label_map.get(game, game) for game in games]
            if not chip_names:
                chip_names = [FEATURE_LABELS.get(feature, feature) for feature in sorted(features)]
            chips = '<div class="chips">' + "".join(
                f"<span>{html.escape(str(name))}</span>" for name in chip_names
            ) + "</div>"
        category = ("SILBER · LIZENZ" if iid == "license_silver" else "GOLD · LIZENZ") if it.get("product_type") == "platform_license" else ("PREMIUM" if it.get("product_type") in {"premium", "ultimate"} else ("COMMUNITY-PAKET" if it.get("product_type") == "community_bundle" else ("PACK" if pack else "EINZEL-GAME")))
        category_class = "sd-shop-kind pack" if pack else "sd-shop-kind"
        icon = "💎" if it.get("product_type") == "platform_license" else ("🎁" if pack else next((char for char in str(it.get("name", ""))[:4] if ord(char) > 255), "🎮"))
        title = html.escape(str(it.get("name") or iid))
        description = html.escape(str(it.get("desc") or ""))
        if owned:
            status = '<span class="sd-shop-state">✓ Vollständig freigeschaltet</span>'
        elif license_active:
            status = '<span class="sd-shop-state">✓ Aktiv · Laufzeit verlängerbar</span>'
        else:
            status = ""
        if owned:
            price_html = ""
        elif selected_price is not None:
            selected_label = html.escape(labels.get(selected_months, ""))
            price_html = (
                f'<div class="price">{selected_price:.2f} '
                f'<span class="unit">EUR · einmalig für {selected_label}</span></div>'
            )
        else:
            price_html = '<div class="price">Preis folgt</div>'
        st.markdown(
            f'<div class="sd-shop-card-top"><span class="{category_class}">{category}</span>{status}</div>'
            f'<div class="sd-shop-icon">{html.escape(icon)}</div>'
            f'<div class="ct">{title}</div><div class="cd">{description}</div>{chips}'
            f'<div class="sd-shop-price-row">{price_html}</div>',
            unsafe_allow_html=True,
        )
        if owned:
            st.caption("Alle Funktionen dieses Angebots sind für deinen Kanal bereits freigeschaltet.")
        elif not it.get("active", True) or not configured:
            st.caption("Dieses Angebot wird gerade vorbereitet und ist noch nicht kaufbar.")
        elif iid in cart:
            st.caption("Laufzeit im Warenkorb: " + labels.get(selected_months, "Lifetime"))
            st.button(
                "✓ Im Warenkorb · entfernen",
                key=f"rm_c_{iid}", on_click=_rm, args=(iid,),
                use_container_width=True,
            )
        else:
            st.selectbox(
                "Laufzeit",
                choices,
                format_func=lambda value: labels[value],
                key=f"shop_duration_{iid}",
            )
            st.button(
                "Zum Warenkorb  →",
                key=f"add_{iid}",
                on_click=_add,
                args=(iid, selected_months),
                type="primary",
                use_container_width=True,
            )


PAYPAL_RETURN_BASE = "https://streamdex.streamlit.app/"
TEBEX_API_BASE = "https://headless.tebex.io/api"


def _tebex_config():
    """Return Tebex Headless configuration. The account token identifies the public webstore."""
    try:
        settings = st.secrets["tebex"]
        account_token = str(settings.get("account_token", "") or "").strip()
        packages = settings.get("packages", {})
    except Exception:
        return None
    if not re.fullmatch(r"[A-Za-z0-9-]{8,120}", account_token):
        return None
    if not isinstance(packages, dict):
        packages = {}
    package_map = {
        str(key): str(value).strip()
        for key, value in packages.items()
        if str(key).strip() and re.fullmatch(r"[0-9]+", str(value).strip())
    }
    return {"account_token": account_token, "packages": package_map}


def _tebex_api_request(config, method, path, payload=None):
    """Call the public Tebex Headless API and return JSON, hiding transport details from customers."""
    url = f"{TEBEX_API_BASE}/{path.lstrip('/')}"
    try:
        response = requests.request(
            method.upper(),
            url,
            json=payload,
            headers={"Accept": "application/json", "Content-Type": "application/json"},
            timeout=15,
        )
        response.raise_for_status()
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError("Ungültige Antwort vom Tebex-Shop.")
        return result
    except requests.RequestException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (400, 404, 422):
            raise ValueError(
                "Tebex hat den Warenkorb abgelehnt. Prüfe, ob alle Paket-IDs und ein verwendeter Gutschein im Tebex-Store existieren."
            ) from exc
        raise RuntimeError(
            "Der Tebex-Shop ist momentan nicht erreichbar. Bitte versuche es gleich erneut."
        ) from exc
    except (ValueError, TypeError) as exc:
        if isinstance(exc, ValueError) and str(exc).startswith(("Tebex hat", "Ungültige Antwort")):
            raise
        raise RuntimeError("Tebex hat eine ungültige Antwort zurückgegeben.") from exc


def _tebex_response_data(response):
    data = response.get("data", response) if isinstance(response, dict) else None
    if not isinstance(data, dict):
        raise ValueError("Tebex hat keine gültigen Warenkorbdaten zurückgegeben.")
    return data


def _tebex_return_url(route, username, order_code):
    query = {
        "shop": "1",
        route: "1",
        "u": str(username or "")[:100],
        "order_ref": str(order_code or "")[:10],
    }
    return f"{PAYPAL_RETURN_BASE}?{urlencode(query)}"


def create_tebex_checkout(order_code):
    """Create/reuse a Tebex basket for a pending StreamDex order, using only server-side order data."""
    order_code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", order_code):
        raise ValueError("Ungültiger Bestellcode.")
    order_ref = db.reference(f"shop/orders/{order_code}")
    order = order_ref.get()
    if not isinstance(order, dict) or order.get("status") != "pending":
        raise ValueError("Diese Bestellung ist nicht mehr offen.")
    if order.get("item") == "tourskip":
        raise ValueError("Das Überspringen des Rundgangs kann derzeit nicht über Tebex bezahlt werden.")

    config = _tebex_config()
    if not config:
        raise RuntimeError("Der Tebex-Shop ist noch nicht eingerichtet.")
    now = int(time.time())
    saved_url = str(order.get("tebex_checkout_url") or "")
    try:
        created_at = int(order.get("tebex_created_at") or 0)
    except (TypeError, ValueError):
        created_at = 0
    saved_ident = str(order.get("tebex_basket_ident") or "")
    if (saved_url.startswith("https://") and urlparse(saved_url).hostname in {"checkout.tebex.io", "pay.tebex.io"}
            and re.fullmatch(r"[A-Za-z0-9-]{8,120}", saved_ident)
            and created_at > 0 and 0 <= now - created_at < 7200):
        return saved_url

    ids = order.get("items")
    if not isinstance(ids, list) or not ids:
        raise ValueError("Diese Bestellung enthält keine gültigen Shop-Produkte.")
    package_ids = []
    grants_by_id = {
        str(grant.get("product_id")): grant
        for grant in order.get("licenses", []) if isinstance(grant, dict)
    }
    for item_id in ids:
        grant = grants_by_id.get(str(item_id), {})
        if str(item_id) in {"license_silver", "license_gold"}:
            days = int(grant.get("duration_days") or 0)
            months = int(grant.get("duration_months") or 0)
            term_key = "7d" if days == 7 else ("lifetime" if months == 0 else f"{months}m")
            package_key = f"{item_id}_{term_key}"
            package_id = config["packages"].get(package_key)
            if term_key == "lifetime" and not package_id:
                package_id = config["packages"].get(str(item_id))
        else:
            package_key = str(item_id)
            package_id = config["packages"].get(package_key)
        if not package_id:
            raise ValueError(
                f"Für „{package_key}“ fehlt die Tebex-Paket-ID. Lege für jede Lizenzlaufzeit ein eigenes Tebex-Paket an und trage die ID unter tebex.packages ein."
            )
        package_ids.append(package_id)

    expected_price = Decimal(_price(order.get("price", "0")))
    if expected_price <= 0:
        raise ValueError("Diese Bestellung hat keinen positiven Zahlbetrag und benötigt keinen Tebex-Checkout.")

    basket_response = _tebex_api_request(
        config,
        "POST",
        f"accounts/{config['account_token']}/baskets",
        {
            "complete_url": _tebex_return_url("tebex_return", order.get("name", ""), order_code),
            "cancel_url": _tebex_return_url("tebex_cancel", order.get("name", ""), order_code),
            "complete_auto_redirect": True,
            "custom": {"streamdex_order": order_code},
        },
    )
    basket = _tebex_response_data(basket_response)
    basket_ident = str(basket.get("ident") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{8,120}", basket_ident):
        raise RuntimeError("Tebex hat keine gültige Warenkorb-ID zurückgegeben.")

    for package_id in package_ids:
        _tebex_api_request(
            config,
            "POST",
            f"baskets/{basket_ident}/packages",
            {"package_id": package_id, "quantity": 1},
        )

    if order.get("coupon"):
        _tebex_api_request(
            config,
            "POST",
            f"accounts/{config['account_token']}/baskets/{basket_ident}/coupons",
            {"coupon_code": str(order["coupon"])},
        )

    basket = _tebex_response_data(
        _tebex_api_request(
            config, "GET", f"accounts/{config['account_token']}/baskets/{basket_ident}"
        )
    )
    if str(basket.get("currency") or "").upper() != "EUR":
        raise ValueError("Der Tebex-Warenkorb ist nicht auf EUR eingestellt. Bitte prüfe die Währung deines Tebex-Stores.")
    try:
        tebex_base_price = Decimal(_price(basket.get("base_price")))
    except Exception as exc:
        raise RuntimeError("Tebex hat keinen prüfbaren Warenkorbpreis zurückgegeben.") from exc
    if tebex_base_price != expected_price:
        raise ValueError(
            f"Der Tebex-Preis ({tebex_base_price:.2f} €) stimmt nicht mit der StreamDex-Bestellung ({expected_price:.2f} €) überein. Prüfe Paketpreise und Gutscheine in Tebex."
        )

    links = basket.get("links") if isinstance(basket.get("links"), dict) else {}
    checkout_url = str(links.get("checkout") or "").strip()
    parsed_checkout = urlparse(checkout_url)
    if parsed_checkout.scheme != "https" or parsed_checkout.hostname not in {"checkout.tebex.io", "pay.tebex.io"}:
        raise RuntimeError("Tebex hat keinen gültigen sicheren Checkout-Link zurückgegeben.")

    order_ref.update({
        "payment_provider": "tebex",
        "tebex_basket_ident": basket_ident,
        "tebex_checkout_url": checkout_url,
        "tebex_created_at": now,
        "tebex_package_ids": package_ids,
    })
    return checkout_url


def handle_tebex_return(order_code):
    """Verify the stored Tebex basket with Tebex before granting anything to a StreamDex account."""
    order_code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", order_code):
        return False, "Die Tebex-Rückgabe enthält keinen gültigen Bestellcode."
    order_ref = db.reference(f"shop/orders/{order_code}")
    order = order_ref.get()
    if not isinstance(order, dict):
        return False, "Die StreamDex-Bestellung wurde nicht gefunden."
    if order.get("status") == "paid":
        # Auch eine bereits bezahlte Bestellung erneut idempotent verbuchen:
        # So werden fehlende Entitlements repariert, falls der erste Schreibvorgang
        # nach der Status-Änderung unterbrochen wurde.
        return fulfill(order_code, manual=True, payment_id=f"tebex:{order.get('tebex_basket_ident') or 'already-paid'}")
    if order.get("status") != "pending" or order.get("payment_provider") != "tebex":
        return False, "Diese Bestellung ist nicht mehr für eine Tebex-Zahlung offen."
    basket_ident = str(order.get("tebex_basket_ident") or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9-]{8,120}", basket_ident):
        return False, "Der Tebex-Warenkorb ist nicht korrekt mit der Bestellung verknüpft."
    config = _tebex_config()
    if not config:
        return False, "Der Tebex-Shop ist momentan nicht verfügbar. Bitte kontaktiere den StreamDex-Support."

    try:
        basket = _tebex_response_data(
            _tebex_api_request(
                config, "GET", f"accounts/{config['account_token']}/baskets/{basket_ident}"
            )
        )
        if basket.get("complete") is not True:
            return False, "Tebex hat diese Zahlung noch nicht als abgeschlossen bestätigt."
        custom = basket.get("custom") if isinstance(basket.get("custom"), dict) else {}
        if str(custom.get("streamdex_order") or "").upper() != order_code:
            return False, "Die Tebex-Bestellung passt nicht zur StreamDex-Bestellung."
        if str(basket.get("currency") or "").upper() != "EUR":
            return False, "Die bestätigte Tebex-Zahlung hatte nicht die erwartete Währung EUR."
        if Decimal(_price(basket.get("base_price"))) != Decimal(_price(order.get("price", "0"))):
            return False, "Der bestätigte Tebex-Betrag stimmt nicht mit der StreamDex-Bestellung überein."
        ok, message = fulfill(order_code, manual=True, payment_id=f"tebex:{basket_ident}")
        return ok, message
    except Exception as exc:
        print(f"[shop] Tebex return failed ({type(exc).__name__})")
        return False, "Die Tebex-Zahlung konnte nicht verifiziert werden. Bitte versuche es erneut oder kontaktiere den Support."


def _paypal_config():
    """Return server-side PayPal app configuration, or None until secrets are configured."""
    try:
        settings = st.secrets["paypal"]
        client_id = str(settings.get("client_id", "") or "").strip()
        client_secret = str(settings.get("client_secret", "") or "").strip()
        mode = str(settings.get("mode", "sandbox") or "sandbox").strip().lower()
        brand_name = str(settings.get("brand_name", "StreamDex") or "StreamDex").strip()[:127]
    except Exception:
        return None
    if not client_id or not client_secret or mode not in {"sandbox", "live"}:
        return None
    return {
        "client_id": client_id,
        "client_secret": client_secret,
        "mode": mode,
        "brand_name": brand_name or "StreamDex",
        "base_url": "https://api-m.paypal.com" if mode == "live" else "https://api-m.sandbox.paypal.com",
    }


def paypal_checkout_enabled():
    """Whether a complete PayPal app config is present in Streamlit Secrets."""
    return _paypal_config() is not None


def _paypal_api_request(config, method, path, payload=None):
    """Call PayPal REST API with server-only credentials and generic browser-safe errors."""
    try:
        token_response = requests.post(
            f"{config['base_url']}/v1/oauth2/token",
            auth=(config["client_id"], config["client_secret"]),
            data={"grant_type": "client_credentials"},
            headers={"Accept": "application/json", "Accept-Language": "de_DE"},
            timeout=15,
        )
        token_response.raise_for_status()
        token_data = token_response.json()
        access_token = str(token_data.get("access_token") or "") if isinstance(token_data, dict) else ""
        if not access_token:
            raise RuntimeError("PayPal access token missing")

        response = requests.request(
            method.upper(),
            f"{config['base_url']}{path}",
            headers={
                "Authorization": f"Bearer {access_token}",
                "Content-Type": "application/json",
                "Accept": "application/json",
            },
            json=payload,
            timeout=20,
        )
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict):
            raise RuntimeError("Unexpected PayPal response")
        return data
    except Exception as exc:
        # Never log credentials, access tokens, or raw provider response bodies.
        print(f"[shop] PayPal API request failed ({type(exc).__name__})")
        raise RuntimeError(
            "PayPal ist gerade nicht erreichbar oder hat die Anfrage abgelehnt. Bitte versuche es erneut."
        ) from None


def _paypal_return_url(route, username, order_code):
    query = {
        "shop": "1",
        route: "1",
        "u": str(username or "")[:100],
        "order_ref": str(order_code or "")[:10],
    }
    return f"{PAYPAL_RETURN_BASE}?{urlencode(query)}"


def create_paypal_checkout(order_code):
    """Create a PayPal order from a server-side pending shop order, never from client-supplied prices."""
    order_code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", order_code):
        raise ValueError("Ungültiger Bestellcode.")
    order_ref = db.reference(f"shop/orders/{order_code}")
    order = order_ref.get()
    if not isinstance(order, dict) or order.get("status") != "pending":
        raise ValueError("Diese Bestellung ist nicht mehr offen.")

    config = _paypal_config()
    if not config:
        raise RuntimeError("Der PayPal-Checkout ist noch nicht konfiguriert.")

    now = int(time.time())
    saved_url = str(order.get("paypal_approval_url") or "")
    try:
        created_at = int(order.get("paypal_created_at") or 0)
    except (TypeError, ValueError):
        created_at = 0
    # Reuse the same approval link for two hours to reduce duplicate payment attempts.
    if (saved_url.startswith("https://") and created_at > 0
            and 0 <= now - created_at < 7200):
        return saved_url

    price = _price(order.get("price", "0"))
    if Decimal(price) <= 0:
        raise ValueError("Kostenlose Bestellungen benötigen keinen PayPal-Checkout.")

    return_url = _paypal_return_url("paypal_return", order.get("name", ""), order_code)
    cancel_url = _paypal_return_url("paypal_cancel", order.get("name", ""), order_code)
    payload = {
        "intent": "CAPTURE",
        "purchase_units": [{
            "reference_id": order_code,
            "custom_id": order_code,
            "invoice_id": order_code,
            "description": str(order.get("item_name") or "StreamDex Game-Module")[:127],
            "amount": {"currency_code": "EUR", "value": price},
        }],
        "payment_source": {
            "paypal": {
                "experience_context": {
                    "brand_name": config["brand_name"],
                    "locale": "de-DE",
                    "shipping_preference": "NO_SHIPPING",
                    "user_action": "PAY_NOW",
                    "return_url": return_url,
                    "cancel_url": cancel_url,
                }
            }
        },
    }
    response = _paypal_api_request(config, "POST", "/v2/checkout/orders", payload)
    paypal_order_id = str(response.get("id") or "").strip()
    links = response.get("links") if isinstance(response.get("links"), list) else []
    approval_url = ""
    for link in links:
        if not isinstance(link, dict) or link.get("rel") not in {"payer-action", "approve"}:
            continue
        candidate = str(link.get("href") or "")
        parsed = urlparse(candidate)
        if parsed.scheme == "https" and parsed.hostname and (
            parsed.hostname == "paypal.com" or parsed.hostname.endswith(".paypal.com")
        ):
            approval_url = candidate
            break
    if not paypal_order_id or not approval_url:
        raise RuntimeError("PayPal hat keinen gültigen Checkout-Link zurückgegeben.")

    order_ref.update({
        "payment_provider": "paypal",
        "paypal_order_id": paypal_order_id,
        "paypal_approval_url": approval_url,
        "paypal_created_at": now,
        "paypal_mode": config["mode"],
    })
    return approval_url


def _find_order_for_paypal_id(paypal_order_id):
    """Find the one pending order to which a PayPal order ID was assigned."""
    orders = db.reference("shop/orders").get() or {}
    if not isinstance(orders, dict):
        return None, None
    for code, order in orders.items():
        if (isinstance(order, dict)
                and str(order.get("paypal_order_id") or "") == paypal_order_id):
            return str(code), order
    return None, None


def handle_paypal_return(paypal_order_id, payer_id=""):
    """Capture only a matching completed EUR payment, then run the existing one-time fulfilment."""
    paypal_order_id = str(paypal_order_id or "").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{8,80}", paypal_order_id):
        return False, "Die PayPal-Rückgabe enthält keine gültige Bestellkennung."
    order_code, order = _find_order_for_paypal_id(paypal_order_id)
    if not order_code or not isinstance(order, dict):
        return False, "Die PayPal-Bestellung wurde in StreamDex nicht gefunden."
    if order.get("status") == "paid":
        # Idempotenter Reparaturlauf fuer bereits bezahlte Bestellungen.
        return fulfill(order_code, manual=True, payment_id=f"paypal:{paypal_order_id}")
    if order.get("status") != "pending" or order.get("payment_provider") != "paypal":
        return False, "Diese Bestellung ist nicht mehr für eine PayPal-Zahlung offen."

    config = _paypal_config()
    if not config:
        return False, "Der PayPal-Checkout ist momentan nicht verfügbar. Bitte melde dich beim StreamDex-Support."

    try:
        result = _paypal_api_request(
            config, "POST", f"/v2/checkout/orders/{paypal_order_id}/capture", {}
        )
        if str(result.get("status") or "").upper() != "COMPLETED":
            return False, "PayPal hat die Zahlung noch nicht als abgeschlossen bestätigt."

        units = result.get("purchase_units")
        if not isinstance(units, list) or not units or not isinstance(units[0], dict):
            return False, "PayPal hat keine überprüfbaren Bestelldetails zurückgegeben."
        unit = units[0]
        external_reference = str(unit.get("custom_id") or unit.get("reference_id") or "")
        if external_reference != order_code:
            return False, "Die PayPal-Zahlung passt nicht zu dieser StreamDex-Bestellung."

        payments = unit.get("payments") if isinstance(unit.get("payments"), dict) else {}
        captures = payments.get("captures") if isinstance(payments.get("captures"), list) else []
        completed = [
            item for item in captures
            if isinstance(item, dict) and str(item.get("status") or "").upper() == "COMPLETED"
        ]
        if not completed:
            return False, "PayPal hat noch keine abgeschlossene Zahlung gemeldet."
        capture = completed[0]
        amount = capture.get("amount") if isinstance(capture.get("amount"), dict) else {}
        if str(amount.get("currency_code") or "").upper() != "EUR":
            return False, "Die PayPal-Zahlung hat eine unerwartete Währung."
        if Decimal(str(amount.get("value") or "0")).quantize(Decimal("0.01")) != Decimal(
            _price(order.get("price", "0"))
        ):
            return False, "Der bestätigte PayPal-Betrag stimmt nicht mit der Bestellung überein."
        capture_id = str(capture.get("id") or "").strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]{5,80}", capture_id):
            return False, "PayPal hat keine gültige Zahlungskennung zurückgegeben."

        capture_ref = db.reference(f"shop/used_paypal_captures/{capture_id}")
        existing = capture_ref.get()
        if existing and (not isinstance(existing, dict) or existing.get("order") != order_code):
            return False, "Diese PayPal-Zahlung wurde bereits einer anderen Bestellung zugeordnet."
        if not existing:
            def reserve(current):
                if current:
                    if isinstance(current, dict) and current.get("order") == order_code:
                        return current
                    raise _Skip()
                return {"order": order_code, "paypal_order_id": paypal_order_id}
            try:
                capture_ref.transaction(reserve)
            except _Skip:
                return False, "Diese PayPal-Zahlung wurde bereits verarbeitet."

        db.reference(f"shop/orders/{order_code}").update({
            "payment_provider": "paypal",
            "paypal_capture_id": capture_id,
            "paypal_captured_at": int(time.time()),
        })
        return fulfill(order_code, manual=True)
    except Exception as exc:
        print(f"[shop] PayPal return failed ({type(exc).__name__})")
        return False, "Die PayPal-Zahlung konnte nicht verifiziert werden. Bitte versuche es erneut oder kontaktiere den Support."


def retry_shop_order(order_code, expected_tid):
    """Prüft eine Bestellung erneut und repariert bezahlte, aber unvollständig freigeschaltete Käufe."""
    code = str(order_code or "").strip().upper()
    if not re.fullmatch(r"SDX-[ABCDEFGHJKLMNPQRSTUVWXYZ23456789]{6}", code):
        return False, "Der Bestellcode ist ungültig."
    order = db.reference(f"shop/orders/{code}").get()
    if not isinstance(order, dict):
        return False, "Die Bestellung wurde im Shop nicht gefunden."
    if str(order.get("tid") or "") != str(expected_tid or ""):
        return False, "Diese Bestellung gehört nicht zum aktuell ausgewählten Twitch-Konto."

    status = str(order.get("status") or "").lower()
    if status == "paid":
        if order.get("item") == "tourskip":
            db.reference(f"tour_skip/{expected_tid}").set({
                "order": code, "source": "payment", "ts": {".sv": "timestamp"}
            })
            return True, "Das Überspringen des Rundgangs wurde wiederhergestellt."
        # Bereits bezahlte Bestellungen dürfen nur die Lizenzschreibvorgänge reparieren.
        return fulfill(code, manual=True, payment_id=f"repair:{code}")
    if status != "pending":
        return False, f"Die Bestellung hat den Status „{status or 'unbekannt'}“ und kann nicht freigeschaltet werden."

    provider = str(order.get("payment_provider") or "").lower()
    if provider == "tebex":
        return handle_tebex_return(code)
    if provider == "paypal":
        paypal_order_id = str(order.get("paypal_order_id") or "")
        if not paypal_order_id:
            return False, "Zur PayPal-Bestellung fehlt die Zahlungskennung. Bitte kontaktiere den Support."
        return handle_paypal_return(paypal_order_id)
    # StreamElements / bisheriger Tip-Ablauf: Betrag und Bestellcode werden erneut geprüft.
    return fulfill(code)


def _render_order_retry_button(code, state_key, expected_tid):
    if st.button("🔄 Zahlung erneut prüfen / Lizenz freischalten", key=f"retry_shop_order_{code}",
                 use_container_width=True):
        ok, message = retry_shop_order(code, expected_tid)
        if ok:
            st.session_state.pop(state_key, None)
            st.session_state.pop(f"tebex_url_{code}", None)
            st.session_state.pop(f"paypal_url_{code}", None)
            st.session_state["flash"] = message
            st.rerun()
        else:
            st.warning(message)


def _order_box(expected_tid=None):
    key = "skip_order" if st.session_state.get("skip_order") else "order"
    code, price = st.session_state[key]
    with st.container(border=True):
        st.markdown(
            '<div class="sd-shop-eyebrow"><span class="sd-shop-dot"></span> CHECKOUT</div>'
            '<div class="ct">Bestellung abschließen</div>'
            '<div class="cd">Sichere Zahlung und automatische Zuordnung zu deinem StreamDex-Kauf.</div>',
            unsafe_allow_html=True,
        )
        st.markdown('<div class="sd-shop-total-label">Zu zahlen</div>', unsafe_allow_html=True)
        st.markdown(f'<div class="sd-shop-total">{html.escape(str(price))} €</div>', unsafe_allow_html=True)

        tebex = _tebex_config()
        if tebex and key == "order":
            st.markdown(
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">1</span>'
                '<div><b>Sicher mit Tebex bezahlen</b><span>Tebex übernimmt den Checkout. Deine StreamDex-Bestellung wird automatisch zugeordnet.</span></div></div>'
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">2</span>'
                '<div><b>Zu StreamDex zurückkehren</b><span>Die Freischaltung erfolgt erst, nachdem StreamDex den Status direkt bei Tebex geprüft hat.</span></div></div>',
                unsafe_allow_html=True,
            )
            error = st.session_state.pop(f"tebex_error_{code}", "")
            if error:
                st.warning(error)
            saved_order = db.reference(f"shop/orders/{code}").get() or {}
            checkout_url = (
                str(st.session_state.get(f"tebex_url_{code}") or "")
                or str(saved_order.get("tebex_checkout_url") or "")
            )
            if not checkout_url:
                if st.button("Tebex-Checkout vorbereiten", type="primary", use_container_width=True):
                    try:
                        checkout_url = create_tebex_checkout(code)
                    except (RuntimeError, ValueError) as exc:
                        st.session_state[f"tebex_error_{code}"] = str(exc)
                        st.rerun()
                    else:
                        st.session_state[f"tebex_url_{code}"] = checkout_url
            order_now = db.reference(f"shop/orders/{code}").get() or {}
            if str(order_now.get("status") or "") == "paid":
                st.success("Zahlung ist im Shop verbucht. Die Lizenzrechte werden geprüft.")
            elif checkout_url:
                st.link_button(
                    "🔒 Sicher mit Tebex bezahlen",
                    checkout_url,
                    type="primary",
                    use_container_width=True,
                )
                st.caption("Der Zahlbetrag und die Währung werden vor der Freischaltung geprüft. Je nach Land kann Tebex Steuern im Checkout ausweisen.")
            if str(order_now.get("status") or "") in {"pending", "paid"} and expected_tid:
                _render_order_retry_button(code, key, expected_tid)
            if str(order_now.get("status") or "") == "pending" and not order_now.get("tebex_basket_ident"):
                if st.button("Bestellung abbrechen", use_container_width=True, key=f"cancel_order_{code}"):
                    cancel_order(code)
                    st.session_state.pop(key, None)
                    st.rerun()
        elif key == "order" and _paypal_config():
            st.markdown(
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">1</span>'
                '<div><b>Sicher mit PayPal bezahlen</b><span>PayPal bestätigt die Zahlung direkt an StreamDex; danach wird dein Lizenzpaket freigeschaltet.</span></div></div>',
                unsafe_allow_html=True,
            )
            saved_order = db.reference(f"shop/orders/{code}").get() or {}
            paypal_url = str(st.session_state.get(f"paypal_url_{code}") or saved_order.get("paypal_approval_url") or "")
            paypal_error = st.session_state.pop(f"paypal_error_{code}", "")
            if paypal_error:
                st.warning(paypal_error)
            if str(saved_order.get("status") or "") == "paid":
                st.success("Zahlung ist im Shop verbucht. Die Lizenzrechte werden geprüft.")
            elif not paypal_url:
                if st.button("PayPal-Checkout vorbereiten", type="primary", use_container_width=True):
                    try:
                        paypal_url = create_paypal_checkout(code)
                    except (RuntimeError, ValueError) as exc:
                        st.session_state[f"paypal_error_{code}"] = str(exc)
                        st.rerun()
                    else:
                        st.session_state[f"paypal_url_{code}"] = paypal_url
            if paypal_url and str(saved_order.get("status") or "") != "paid":
                st.link_button("💳 Sicher mit PayPal bezahlen", paypal_url, type="primary", use_container_width=True)
            if str(saved_order.get("status") or "") in {"pending", "paid"} and expected_tid:
                _render_order_retry_button(code, key, expected_tid)
            if str(saved_order.get("status") or "") == "pending":
                if st.button("Bestellung abbrechen", use_container_width=True, key=f"cancel_order_{code}"):
                    cancel_order(code)
                    st.session_state.pop(key, None)
                    st.rerun()
        else:
            if key == "order":
                st.info("Tebex ist noch nicht vollständig eingerichtet. Bis dahin bleibt der bisherige StreamElements-Ablauf verfügbar.")
            st.markdown(
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">1</span>'
                '<div><b>Tip-Seite öffnen</b><span>Öffne die StreamElements-Seite und sende den angezeigten Betrag.</span></div></div>'
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">2</span>'
                '<div><b>Bestellcode übernehmen</b><span>Kopiere den Code aus dem Feld unten und füge ihn als Tip-Nachricht ein.</span></div></div>'
                '<div class="sd-shop-checkout-step"><span class="sd-shop-checkout-num">3</span>'
                '<div><b>Zahlung prüfen</b><span>Nach dem Tip hier prüfen lassen und freischalten.</span></div></div>',
                unsafe_allow_html=True,
            )
            st.code(code, language=None)
            st.link_button(
                "Zur Tip-Seite  ↗",
                st.secrets["streamelements"]["tip_url"],
                type="primary",
                use_container_width=True,
            )
            st.caption(
                f"Öffne StreamElements und sende genau **{price} €** als Tip. "
                f"Füge den Bestellcode **{code}** in die Nachrichten ein. "
                "Nach erfolgreicher Zahlung hier auf „Zahlung prüfen & Lizenz aktivieren“ klicken."
            )
            if expected_tid:
                _render_order_retry_button(code, key, expected_tid)
            else:
                if st.button("Zahlung prüfen & Lizenz aktivieren", type="primary", use_container_width=True):
                    ok, msg = fulfill(code)
                    if ok:
                        st.session_state.pop(key, None)
                        st.session_state["flash"] = msg
                        st.rerun()
                    else:
                        st.warning(msg)
            if st.button("Bestellung abbrechen", use_container_width=True, key=f"cancel_order_{code}"):
                cancel_order(code)
                st.session_state.pop(key, None)
                st.rerun()

def _cart_box(tid, name, items, have, have_features=None):
    durations = st.session_state.setdefault("cart_durations", {})
    ids, total, savings, _ = cart_view(
        st.session_state.get("cart", []), items, have, durations, have_features
    )
    with st.container(border=True):
        st.markdown(
            f'<div class="sd-shop-cart-head"><div class="ct">Dein Warenkorb</div>'
            f'<span class="sd-shop-cart-count">{len(ids)}</span></div>',
            unsafe_allow_html=True,
        )
        if not ids:
            st.markdown(
                '<div class="sd-shop-empty"><strong>Noch ist hier Platz.</strong><br>'
                'Wähle ein Game oder ein Paket und lege die gewünschte Laufzeit fest.</div>',
                unsafe_allow_html=True,
            )
            st.markdown('<div class="sd-shop-legal">🔒 Kaufrechte werden deinem Twitch-Konto zugeordnet.</div>', unsafe_allow_html=True)
            return
        duration_labels = {months: label for months, label in DURATION_OPTIONS + LICENSE_DURATION_OPTIONS}
        for item_id in ids:
            months = int(durations.get(item_id, 0))
            price = duration_price(items[item_id], months)
            left, right = st.columns([5, 1])
            left.markdown(
                f'<div class="sd-shop-cart-line"><b>{html.escape(items[item_id]["name"])}</b><br>'
                f'<span class="sd-shop-total-label">{html.escape(duration_labels.get(months, "Lifetime"))} · '
                f'{price:.2f} €</span></div>',
                unsafe_allow_html=True,
            )
            right.button("✕", key=f"x_{item_id}", on_click=_rm, args=(item_id,), help="Aus dem Warenkorb entfernen")
        st.divider()
        coupon_code = st.session_state.get("coupon")
        valid_coupon, coupon, _message = validate_coupon(coupon_code) if coupon_code else (False, None, "")
        if coupon_code and not valid_coupon:
            st.session_state.pop("coupon", None)
        if valid_coupon:
            col_text, col_remove = st.columns([4, 1])
            col_text.markdown(
                '<div class="sd-shop-cart-line">🎟️ <b>'
                + html.escape(str(coupon["code"]))
                + "</b><br><span class='sd-shop-total-label'>"
                + (f'Guthaben {float(coupon.get("balance") or 0):.2f} €' if coupon.get("type") == "amount"
                   else f'Rabatt {coupon.get("percent")} %')
                + "</span></div>",
                unsafe_allow_html=True,
            )
            col_remove.button("✕", key="x_coupon", on_click=lambda: st.session_state.pop("coupon", None), help="Gutschein entfernen")
        else:
            col_code, col_apply = st.columns([3, 1.5])
            code_input = col_code.text_input(
                "Gutschein- oder Partner-Code", key="coupon_in",
                placeholder="Code eingeben", label_visibility="collapsed",
            )
            if col_apply.button("Einlösen", use_container_width=True):
                good, _coupon, message = validate_coupon(code_input)
                if good:
                    st.session_state["coupon"] = code_input.strip().upper()
                    st.rerun()
                else:
                    st.error(message)
        final, discount = apply_coupon(total, coupon if valid_coupon else None)
        st.markdown('<div class="sd-shop-total-label">Gesamtsumme</div>', unsafe_allow_html=True)
        st.markdown(
            f'<div class="sd-shop-total">{final:.2f} €</div>'
            + (f'<span class="old">{total:.2f} €</span>' if discount > 0 else ""),
            unsafe_allow_html=True,
        )
        agree = st.checkbox(
            "Ich stimme der sofortigen Freischaltung zu und bestätige die Hinweise zum Widerrufsrecht."
        )
        if st.button(
            "🎁 Kostenlos freischalten" if final == 0 else "Sichere Bestellung erstellen",
            type="primary", disabled=not agree, use_container_width=True,
        ):
            try:
                order_code, order_price = create_cart_order(
                    tid, name, ids, items, coupon_code if valid_coupon else "",
                    st.session_state.get("gift_data"), durations=durations,
                )
            except ValueError as exc:
                st.error(str(exc))
            else:
                st.session_state["cart"] = []
                st.session_state["cart_durations"] = {}
                if Decimal(order_price) == 0:
                    ok, message = fulfill(order_code, manual=True)
                    if ok:
                        st.session_state["flash"] = message
                        st.session_state["download_order_code"] = order_code
                    else:
                        st.error(message)
                else:
                    st.session_state["order"] = (order_code, order_price)
                    if paypal_checkout_enabled():
                        try:
                            st.session_state[f"paypal_url_{order_code}"] = create_paypal_checkout(order_code)
                        except (RuntimeError, ValueError) as exc:
                            st.session_state[f"paypal_error_{order_code}"] = str(exc)
                st.rerun()
def render_shop(games):
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown(
        '<div class="sd-shop-hero">'
        '<div class="sd-shop-eyebrow"><span class="sd-shop-dot"></span> STREAMDEX OS · LIZENZ-SHOP</div>'
        '<h1>Mach deinen Stream <span>interaktiver.</span></h1>'
        '<p>Wähle FREE, SILBER oder GOLD. SILBER und GOLD sind einmalige Lizenzen mit fester Laufzeit – keine Abos und keine automatische Verlängerung.</p>'
        '<div class="sd-shop-hero-foot"><span>🆓 FREE</span><span>🥈 SILBER</span><span>🥇 GOLD</span><span>🗓️ 7 Tage bis Lifetime</span><span>✓ Keine automatische Verlängerung</span></div>'
        '</div>',
        unsafe_allow_html=True,
    )
    if st.session_state.get("flash"):
        st.success(st.session_state.pop("flash"))
        st.balloons()
    ensure_catalog_items(games)
    migrate_all_legacy_paid_orders()
    cfg = shop_settings()
    if cfg.get("banner"):
        st.markdown(f'<div class="banner">📣 {html.escape(str(cfg["banner"]))}</div>', unsafe_allow_html=True)
    if cfg.get("open", True) is False:
        st.markdown(
            '<div class="sd-shop-empty"><strong>Shop gerade pausiert.</strong><br>'
            'Der Verkauf ist aktuell geschlossen. Bereits freigeschaltete Games bleiben erhalten. Schau später wieder vorbei.</div>',
            unsafe_allow_html=True,
        )
        return

    st.markdown('<div class="sd-shop-section-title">01 · Dein Twitch-Kanal</div>', unsafe_allow_html=True)
    st.markdown('<div class="sd-shop-section-sub">Damit deine Käufe beim richtigen Kanal landen, wähle zuerst dein registriertes Konto aus.</div>', unsafe_allow_html=True)
    with st.container(border=True):
        account_col, helper_col = st.columns([1.1, 1], gap="large", vertical_alignment="center")
        with account_col:
            name = st.text_input(
                "Twitch-Name",
                value=str(st.query_params.get("u", "")),
                placeholder="z. B. mein_twitchkanal",
                help="Verwende den Twitch-Namen, mit dem du StreamDex bereits einmal gestartet hast.",
            )
        with helper_col:
            st.markdown(
                '<div class="sd-shop-account-copy"><span class="sd-shop-account-tag">● KANAL-ZUORDNUNG</span>'
                '<p>Dein Kauf wird deinem Streamer-Konto zugeordnet. Du musst dich nicht mit deinem Twitch-Passwort im Shop anmelden.</p>'
                '<p>Dein Kanal muss StreamDex mindestens einmal gestartet haben, damit er hier gefunden wird.</p></div>',
                unsafe_allow_html=True,
            )
    if not name.strip():
        st.markdown(
            '<div class="sd-shop-empty"><strong>Starte mit deinem Twitch-Namen.</strong><br>'
            'Sobald dein registrierter Kanal erkannt wurde, kannst du Games auswählen und zum Warenkorb hinzufügen.</div>',
            unsafe_allow_html=True,
        )
        return
    tid, profile = find_streamer(name)
    if not tid:
        st.error("Kanal nicht gefunden. Starte StreamDex einmal mit diesem Twitch-Account und versuche es danach erneut.")
        return
    if st.session_state.get("cart_tid") != tid:
        st.session_state.update(cart=[], cart_tid=tid)
        st.session_state.pop("order", None)
        st.session_state.pop("download_order_code", None)
        st.session_state.pop("coupon", None)
    have_features = owned_features(tid)
    have = owned_games(tid)
    all_items = load_items(active_only=False)
    # Der öffentliche Shop bietet ausschließlich die drei Lizenzstufen an; auch deaktivierte Lizenzen bleiben sichtbar.
    items = {key: all_items[key] for key in ("license_silver", "license_gold") if key in all_items}
    if not items:
        st.info("Aktuell gibt es keine aktiven Angebote.")
        return
    st.markdown(
        '<div class="sd-shop-account"><div class="sd-shop-account-tag">✓ KANAL ERKANNT</div>'
        f'<div class="ct">{html.escape(str(profile.get("twitch_username") or name))}</div>'
        f'<div class="sd-shop-account-copy">StreamDex-Version: {html.escape(str(profile.get("app_version", "?")))} · '
        f'{len(have)} Game(s) bereits freigeschaltet</div></div>',
        unsafe_allow_html=True,
    )

    gift = st.toggle(
        "🎁 Als Geschenk für diesen Kanal kaufen",
        value=str(st.query_params.get("gift", "")) == "1",
        help="Die gekauften Games werden für den oben ausgewählten Twitch-Kanal freigeschaltet.",
    )
    st.session_state["gift_data"] = None
    if gift:
        with st.container(border=True):
            st.markdown('<div class="ct">Eine kleine Nachricht mitschicken</div>', unsafe_allow_html=True)
            gift_from_col, gift_msg_col = st.columns(2)
            gift_from = gift_from_col.text_input("Dein Name (optional)", max_chars=40, placeholder="Dein Twitch-Name")
            gift_message = gift_msg_col.text_input("Grußnachricht (optional)", max_chars=100, placeholder="Viel Spaß mit den Games!")
            st.session_state["gift_data"] = {"from": gift_from.strip(), "msg": gift_message.strip()}
            st.caption("Der Empfänger bekommt die Freischaltung automatisch nach erfolgreicher Zahlung.")

    st.markdown('<div class="sd-shop-section-title">02 · Wähle deine Lizenz</div>', unsafe_allow_html=True)
    st.markdown('<div class="sd-shop-section-sub">Im StreamDex-Shop gibt es nur FREE, SILBER und GOLD. Alle anderen Einzelmodule und Spielepakete werden hier nicht angeboten.</div>', unsafe_allow_html=True)
    cart = st.session_state.get("cart", [])
    free_col, silver_col, gold_col = st.columns(3, gap="medium")
    with free_col:
        with st.container(border=True):
            st.markdown('<div class="sd-shop-card-top"><span class="sd-shop-kind">KOSTENLOS</span><span class="sd-shop-state">✓ Immer verfügbar</span></div><div class="sd-shop-icon">🆓</div><div class="ct">StreamDex FREE</div><div class="cd">Der kostenlose Einstieg in StreamDex. Kein Kauf und keine Laufzeit.</div><div class="sd-shop-price-row"><div class="price">0,00 <span class="unit">EUR · dauerhaft kostenlos</span></div></div>', unsafe_allow_html=True)
            st.caption("FREE benötigt keine Bestellung und wird nicht in den Warenkorb gelegt.")
    with silver_col:
        if "license_silver" in items:
            _card("license_silver", items["license_silver"], items, have, cart, have_features)
    with gold_col:
        if "license_gold" in items:
            _card("license_gold", items["license_gold"], items, have, cart, have_features)
    _, right = st.columns([2.15, 1], gap="large")
    with right:
        if st.session_state.get("order"):
            _order_box(expected_tid=tid)
        else:
            _cart_box(tid, profile.get("twitch_username"), items, have, have_features)

    with st.expander("Rechtliches & Hilfe"):
        settings = st.secrets.get("shop", {})
        st.markdown(
            f"[Impressum]({settings.get('impressum_url', '#')}) · "
            f"[AGB]({settings.get('agb_url', '#')}) · "
            f"[Widerruf]({settings.get('widerruf_url', '#')})"
        )
        st.caption("Fragen zur Freischaltung? Prüfe zuerst den Bestellcode und den Status der Zahlung.")


SKIP_PRICE = "2.00"


def render_tour_skip():
    """Öffentliche Seite /?skip=1&u=<twitchname>: 2 € Spende, um den Rundgang in der App zu überspringen."""
    st.markdown(CSS, unsafe_allow_html=True)
    st.markdown('<div class="hero"><h1>⏭ Rundgang überspringen</h1><p>Einmalig 2 € für FREE. Mit einer aktiven SILBER- oder GOLD-Lizenz ist das Überspringen bereits enthalten.</p>'
                '<div class="steps"><span>1 · Twitch-Name eingeben</span><span>2 · Code erzeugen</span><span>3 · Per Tip bezahlen</span><span>4 · In der App prüfen</span></div></div>',
                unsafe_allow_html=True)
    name = st.text_input("Dein Twitch-Name", value=str(st.query_params.get("u", "")), placeholder="z.B. meinkanal")
    if not name.strip():
        st.info("Gib deinen Twitch-Namen ein. Du musst die Streamdex-App mindestens einmal gestartet haben.")
        return
    tid, p = find_streamer(name)
    if not tid:
        st.error("Kein Konto mit diesem Namen gefunden. Starte die Streamdex-App einmal mit deinem Twitch-Account.")
        return
    if st.session_state.get("skip_tid") != tid:
        st.session_state.pop("skip_order", None)
        st.session_state["skip_tid"] = tid
    _sync_tour_skip_license_access(tid)
    skip_record = db.reference(f"tour_skip/{tid}").get()
    if skip_record:
        if isinstance(skip_record, dict) and skip_record.get("source") == "license":
            st.success(
                f"✅ Das Überspringen des Rundgangs ist für **{p.get('twitch_username')}** "
                f"über die aktive **{skip_record.get('tier', 'SILBER')}-Lizenz** enthalten."
            )
        else:
            st.success(f"✅ Für **{p.get('twitch_username')}** ist das Überspringen schon freigeschaltet. Klicke in der App auf „Ich habe bezahlt – prüfen“.")
        return
    if not st.session_state.get("skip_order"):
        st.caption(f"Konto: **{p.get('twitch_username')}**")
        if st.button(f"🧾 Bestellcode für {SKIP_PRICE} € erzeugen", type="primary"):
            code = "SDX-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6))
            db.reference(f"shop/orders/{code}").set({
                "tid": tid, "name": p.get("twitch_username"), "item": "tourskip", "item_name": "Rundgang überspringen",
                "items": [], "games": [], "price": SKIP_PRICE, "gross": SKIP_PRICE, "status": "pending", "ts": {".sv": "timestamp"}})
            st.session_state["skip_order"] = (code, SKIP_PRICE)
            st.rerun()
    else:
        _order_box(expected_tid=tid)
    with st.expander("Rechtliches"):
        sec = st.secrets.get("shop", {})
        st.markdown(f"[Impressum]({sec.get('impressum_url', '#')}) · [AGB]({sec.get('agb_url', '#')}) · [Widerruf]({sec.get('widerruf_url', '#')})")


def admin_free_week_panel():
    """Global timed access override shown inside Admin → Game-Freigaben."""
    st.subheader("🎉 Free Weekend / Free Week – zeitlich begrenzte globale Freigabe")
    free_cfg = db.reference("shop/free_week").get() or {}
    with st.form("shop_free_week"):
        fw_enabled = st.toggle("Free Week aktivieren", value=bool(free_cfg.get("enabled", False)))
        current_features = [key for key in free_cfg.get("features", []) if key in FEATURE_LABELS and not key.startswith("legacy.")]
        saved_tier = str(free_cfg.get("license_tier") or "").upper()
        tier_options = ["Eigene Funktionsauswahl", "SILBER komplett testen", "GOLD komplett testen"]
        tier_index = 1 if saved_tier == "SILBER" else (2 if saved_tier == "GOLD" else 0)
        fw_mode = st.selectbox("Freigabe für das Free Weekend / Free Week", tier_options, index=tier_index)
        fw_tier = "SILBER" if fw_mode.startswith("SILBER") else ("GOLD" if fw_mode.startswith("GOLD") else "")
        if fw_tier == "SILBER":
            fw_features = list(SILVER_FEATURES)
            st.caption("Alle SILBER-Funktionen werden im gewählten Zeitraum testweise freigegeben.")
        elif fw_tier == "GOLD":
            fw_features = list(GOLD_FEATURES)
            st.caption("Alle SILBER- und GOLD-Funktionen werden im gewählten Zeitraum testweise freigegeben.")
        else:
            fw_features = st.multiselect(
                "Einzelne Inhalte für alle freigeben",
                options=[key for key in FEATURE_LABELS if not key.startswith("legacy.")],
                default=current_features,
                format_func=lambda key: FEATURE_LABELS[key],
            )
        shop_tz = ZoneInfo("Europe/Berlin")
        now_local = datetime.now(shop_tz)
        current_start = datetime.fromtimestamp(int(free_cfg.get("starts_at_ms") or int(now_local.timestamp() * 1000)) / 1000, shop_tz)
        current_end = datetime.fromtimestamp(int(free_cfg.get("ends_at_ms") or int((now_local + timedelta(days=7)).timestamp() * 1000)) / 1000, shop_tz)
        fw_start_date = st.date_input("Startdatum", value=current_start.date(), key="shop_fw_start_date")
        fw_start_time = st.time_input("Startzeit", value=current_start.time().replace(second=0, microsecond=0), key="shop_fw_start_time")
        fw_end_date = st.date_input("Enddatum", value=current_end.date(), key="shop_fw_end_date")
        fw_end_time = st.time_input("Endzeit", value=current_end.time().replace(second=0, microsecond=0), key="shop_fw_end_time")
        fw_saved = st.form_submit_button("Free Weekend speichern")
    if fw_saved:
        start_dt = datetime.combine(fw_start_date, fw_start_time, tzinfo=ZoneInfo("Europe/Berlin"))
        end_dt = datetime.combine(fw_end_date, fw_end_time, tzinfo=ZoneInfo("Europe/Berlin"))
        start_ms = int(start_dt.timestamp() * 1000)
        end_ms = int(end_dt.timestamp() * 1000)
        if fw_enabled and not fw_features:
            st.error("Bitte mindestens einen Inhalt für die Free Week auswählen.")
        elif end_ms <= start_ms:
            st.error("Das Ende muss nach dem Start liegen.")
        else:
            free_week_payload = {
                "enabled": bool(fw_enabled), "features": fw_features if fw_enabled else [],
                "starts_at_ms": start_ms, "ends_at_ms": end_ms,
                "updated_at_ms": int(time.time() * 1000),
            }
            if fw_tier:
                free_week_payload["license_tier"] = fw_tier
            db.reference("shop/free_week").set(free_week_payload)
            db.reference("game_flags/free_week").set(free_week_payload)
            st.success("Free Week gespeichert. Die Freigabe gilt für alle Nutzer nur innerhalb des gewählten Zeitfensters.")
            st.rerun()


def admin_shop_panel(games):
    items = load_items(active_only=False)
    cfg = shop_settings()
    st.subheader("⚙️ Shop-Einstellungen (global)")
    with st.form("shop_cfg"):
        op = st.toggle("Shop geöffnet", value=cfg.get("open", True))
        bn = st.text_input("Banner-Hinweis (optional, oben im Shop)", value=cfg.get("banner", ""), max_chars=200)
        if st.form_submit_button("💾 Speichern"):
            db.reference("shop/settings").set({"open": op, "banner": bn.strip()})
            st.success("Gespeichert.")
    st.caption("Globale Game-Freigaben bleiben standardmäßig deaktiviert. Kostenlose Zugänge werden ausschließlich über eine zeitlich begrenzte Free Week geöffnet.")


    st.subheader("💶 Preise & Sichtbarkeit")
    game_items = [(k, v) for k, v in items.items() if v.get("kind", "game") == "game"]
    license_items = [(k, v) for k, v in items.items() if v.get("product_type") == "platform_license"]
    pack_items = [(k, v) for k, v in items.items() if v.get("kind") == "pack" and v.get("product_type") != "platform_license"]
    active_count = sum(1 for _, item in items.items() if item.get("active", True))
    configured_count = sum(1 for _, item in items.items() if all(duration_price(item, months) is not None for months, _ in (LICENSE_DURATION_OPTIONS if item.get("product_type") == "platform_license" else DURATION_OPTIONS)))
    m1, m2, m3 = st.columns(3)
    m1.metric("Artikel gesamt", len(items))
    m2.metric("Im Shop aktiv", active_count)
    m3.metric("Vollständig bepreist", f"{configured_count}/{len(items)}")
    st.caption("Ein StreamDex-Download für alle. Du verwaltest hier Produktrechte, Laufzeitpreise und die Sichtbarkeit im Shop.")
    st.caption("FREE · 0,00 €: Basiszugang ohne Kauf. SILBER und GOLD gibt es als einmalige Lizenz für 7 Tage, 1 Monat, 3 Monate, 6 Monate, 1 Jahr oder Lifetime. Keine Abos, keine automatische Verlängerung. Für Tebex benötigt jede Laufzeit eine eigene Paket-ID (z. B. license_silver_7d oder license_gold_12m) unter tebex.packages.")
    st.markdown("""
    <style>
    .st-key-shop_admin_card_slot [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_megaslot [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_steal [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_raffel [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_gambel [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_hilo [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_raffle [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_fishing [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_mining [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_farming [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_race [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_arena [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_casino [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_abenteuer [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_action [data-testid="stVerticalBlockBorderWrapper"],
    .st-key-shop_admin_card_pack_komplett [data-testid="stVerticalBlockBorderWrapper"] {
      border: 1px solid rgba(139,92,246,.28) !important;
      border-radius: 16px !important;
      box-shadow: 0 8px 24px rgba(3,7,18,.18), inset 0 1px 0 rgba(255,255,255,.025);
    }
    .shop-admin-pill { display:inline-block; border-radius:999px; padding:3px 9px; font-size:.72rem;
      font-weight:800; letter-spacing:.02em; background:rgba(139,92,246,.14); border:1px solid rgba(167,139,250,.25); color:#c4b5fd; }
    .shop-admin-ready { color:#86efac; background:rgba(34,197,94,.10); border-color:rgba(34,197,94,.24); }
    .shop-admin-missing { color:#fbbf24; background:rgba(245,158,11,.10); border-color:rgba(245,158,11,.24); }
    </style>
    """, unsafe_allow_html=True)
    if not items:
        st.info("Noch kein Katalog. Er wird beim ersten Shop-Aufruf angelegt oder unten über „Standard-Katalog“.")
    else:
        filter_col, search_col = st.columns([1, 2], vertical_alignment="bottom")
        item_filter = filter_col.selectbox(
            "Produkttyp",
            ["Alle Artikel", "🎮 Einzel-Games", "🎁 Packs", "💎 Plattform-Lizenzen"],
            key="shop_admin_item_filter",
        )
        search = search_col.text_input(
            "Artikel suchen",
            placeholder="Name oder Artikel-ID eingeben …",
            key="shop_admin_item_search",
        ).strip().lower()
        if item_filter == "🎮 Einzel-Games":
            visible_items = game_items
        elif item_filter == "🎁 Packs":
            visible_items = pack_items
        elif item_filter == "💎 Plattform-Lizenzen":
            visible_items = license_items
        else:
            visible_items = list(items.items())
        if search:
            visible_items = [
                (item_id, item) for item_id, item in visible_items
                if search in item_id.lower()
                or search in str(item.get("name", "")).lower()
                or search in str(item.get("desc", "")).lower()
            ]
        if not visible_items:
            st.info("Keine Artikel passen zu deiner Suche.")
        else:
            for row_start in range(0, len(visible_items), 2):
                cols = st.columns(2, gap="medium")
                for col, (item_id, item) in zip(cols, visible_items[row_start:row_start + 2]):
                    with col:
                        with st.container(border=True, key=f"shop_admin_card_{item_id}"):
                            label = str(item.get("name", item_id))
                            kind = item.get("kind", "game")
                            is_license = item.get("product_type") == "platform_license"
                            kind_label = "💎 PLATTFORM-LIZENZ" if is_license else ("🎁 PACK" if kind == "pack" else "🎮 EINZEL-GAME")
                            configured_terms = len(item.get("duration_prices", {})) if isinstance(item.get("duration_prices"), dict) else 0
                            item_duration_options = LICENSE_DURATION_OPTIONS if is_license else DURATION_OPTIONS
                            ready_terms = sum(1 for months, _ in item_duration_options if duration_price(item, months) is not None)
                            ready = ready_terms == len(item_duration_options)
                            state_label = f"{ready_terms}/{len(item_duration_options)} Lizenzlaufzeiten konfiguriert" if is_license else f"{ready_terms}/{len(item_duration_options)} Laufzeiten konfiguriert"
                            state_class = "shop-admin-ready" if ready else "shop-admin-missing"
                            st.markdown(
                                f"<div style='display:flex;align-items:center;justify-content:space-between;gap:8px;flex-wrap:wrap'>"
                                f"<span class='shop-admin-pill'>{html.escape(kind_label)}</span>"
                                f"<span class='shop-admin-pill {state_class}'>{html.escape(state_label)}</span></div>"
                                f"<h3 style='margin:.65rem 0 .15rem;font-size:1.05rem'>{html.escape(label)}</h3>",
                                unsafe_allow_html=True,
                            )
                            description = str(item.get("desc") or "").strip()
                            if description:
                                st.caption(description)
                            with st.form(f"shop_admin_edit_{item_id}"):
                                current_prices = item.get("duration_prices") if isinstance(item.get("duration_prices"), dict) else {}
                                price_values = {}
                                if is_license:
                                    st.caption("Einmalige Lizenzpreise: 7 Tage, 1 Monat, 3 Monate, 6 Monate, 1 Jahr oder Lifetime. Keine automatische Verlängerung.")
                                else:
                                    st.caption("Lege für dieses Produkt eigene Preise für jede Laufzeit fest.")
                                price_cols = st.columns(3)
                                item_duration_options = LICENSE_DURATION_OPTIONS if is_license else DURATION_OPTIONS
                                for index, (months, duration_label) in enumerate(item_duration_options):
                                    duration_key = "7d" if months == -7 else ("lifetime" if months == 0 else str(months))
                                    raw_value = current_prices.get(duration_key)
                                    try:
                                        default_value = float(raw_value) if raw_value not in (None, "") else None
                                    except (TypeError, ValueError):
                                        default_value = None
                                    if default_value is None and is_license:
                                        default_value = float(PRODUCT_CATALOG[item_id]["duration_prices"][duration_key])
                                    column = price_cols[index % len(price_cols)]
                                    price_values[duration_key] = column.number_input(
                                        duration_label + " (€)", min_value=0.50, max_value=500.00,
                                        step=0.50, value=default_value, format="%.2f",
                                        placeholder="Preis eintragen", key=f"shop_admin_price_{item_id}_{duration_key}",
                                    )
                                active = st.toggle(
                                    "Im Shop sichtbar",
                                    value=bool(item.get("active", False)),
                                    key=f"shop_admin_active_{item_id}",
                                )
                                saved = st.form_submit_button(
                                    "Lizenzpreise speichern" if is_license else "Laufzeitpreise speichern",
                                    type="primary",
                                    use_container_width=True,
                                )
                            if saved:
                                if len(price_values) != len(item_duration_options) or any(value is None or not 0.50 <= float(value) <= 500.00 for value in price_values.values()):
                                    st.error("Bitte trage alle sechs Laufzeitpreise zwischen 0,50 € und 500,00 € ein.")
                                else:
                                    saved_prices = {key: round(float(value), 2) for key, value in price_values.items()}
                                    patch = {
                                        "price": float(price_values["lifetime"]),
                                        "duration_prices": saved_prices,
                                        "pricing_required": False,
                                        "active": bool(active),
                                    }
                                    db.reference(f"shop/items/{item_id}").update(patch)
                                    st.toast(f"{label} gespeichert.", icon="✅")
                                    st.rerun()
    with st.expander("🧰 Artikel bearbeiten / neu anlegen / Standard-Katalog"):
        editable_items = [key for key, value in items.items() if value.get("product_type") != "platform_license"]
        pick = st.selectbox("Artikel", ["➕ Neu"] + editable_items, key="shop_pick")
        cur = items.get(pick, {})
        with st.form("shop_item"):
            iid = st.text_input("Artikel-ID (a-z, 0-9, _)", value="" if pick == "➕ Neu" else pick, disabled=pick != "➕ Neu")
            nm = st.text_input("Name", value=cur.get("name", ""))
            ds = st.text_area("Beschreibung", value=cur.get("desc", ""))
            kd = st.selectbox("Typ", ["game", "pack"], index=1 if cur.get("kind") == "pack" else 0)
            pr = st.number_input("Preis (€)", 0.5, 500.0, float(cur.get("price", 4.99)), 0.5)
            gm = st.multiselect("Schaltet frei", list(games), default=[g for g in cur.get("games", []) if g in games], format_func=lambda k: games[k])
            act = st.checkbox("Aktiv", value=cur.get("active", True))
            dl_url = st.text_input("Direkter Download-Link (HTTPS; nur Einzel-Games)", value=cur.get("download_url", ""), disabled=kd == "pack", help="Link zur ZIP- oder EXE-Datei dieses Games. Wird erst nach bezahlter Bestellung angezeigt.")
            if st.form_submit_button("💾 Speichern"):
                key = (iid if pick == "➕ Neu" else pick).strip().lower()
                if not key.replace("_", "").isalnum() or not nm.strip() or not gm:
                    st.error("ID, Name und mindestens ein Game sind Pflicht.")
                elif kd == "game" and len(gm) != 1:
                    st.error("Ein Einzel-Game-Artikel muss genau ein Game freischalten. Nutze für mehrere Games den Typ „pack“.")
                elif dl_url.strip() and kd == "game" and not _safe_download_url(dl_url):
                    st.error("Der Download-Link muss eine gültige HTTPS-Adresse ohne Zugangsdaten enthalten.")
                else:
                    db.reference(f"shop/items/{key}").set({"kind": kd, "name": nm.strip(), "desc": ds.strip(), "price": pr, "games": gm,
                                                          "active": act, "sort": cur.get("sort", 50 if kd == "game" else 150),
                                                          "download_url": _safe_download_url(dl_url) if kd == "game" else ""})
                    st.rerun()
        if pick != "➕ Neu" and st.button("🗑️ Artikel löschen"):
            db.reference(f"shop/items/{pick}").delete()
            st.rerun()
        st.divider()
        ok = st.checkbox("Produktkatalog (8 Einzel-Games + 7 Packs + SILBER + GOLD) neu anlegen. Überschreibt ALLE Artikel und Preise!")
        if st.button("♻️ Standard-Katalog anlegen", disabled=not ok):
            db.reference("shop/items").set(default_items(games))
            st.rerun()

    st.subheader("🧾 Bestellungen")
    orders = db.reference("shop/orders").get() or {}
    df = pd.DataFrame([dict(o, order_id=k) for k, o in orders.items() if isinstance(o, dict)])
    if df.empty:
        st.info("Noch keine Bestellungen.")
        return
    df["price"] = df["price"].astype(float)
    df["ts"] = pd.to_datetime(df["ts"], unit="ms", utc=True).dt.tz_convert("Europe/Berlin").dt.strftime("%d.%m.%Y %H:%M")
    pend = df[df["status"] == "pending"]["order_id"].tolist()
    if pend:
        c1, c2 = st.columns([3, 1])
        code = c1.selectbox("Offene Bestellung manuell verbuchen (Tip ohne/mit falschem Code)", pend)
        if c2.button("✅ Verbuchen"):
            st.info(fulfill(code, manual=True)[1])
    paid = df[df["status"] == "paid"]
    c1, c2 = st.columns(2)
    c1.metric("Umsatz (brutto, vor Gebühren)", f"{paid['price'].sum():.2f} €")
    c2.metric("Bezahlte Bestellungen", len(paid))
    # Alte Bestellungen behalten ihren ursprünglichen item_name. Die Laufzeit wird
    # deshalb zusätzlich aus dem gespeicherten Lizenzbeleg gelesen und sichtbar gemacht.
    duration_by_order = {
        str(code): _order_duration_label(order)
        for code, order in orders.items() if isinstance(order, dict)
    }
    df["Laufzeit"] = df["order_id"].map(lambda code: duration_by_order.get(str(code), "Laufzeit nicht gespeichert"))
    df["Artikel / Laufzeit"] = df.apply(
        lambda row: (
            str(row.get("item_name") or "")
            if str(row.get("item_name") or "").endswith(" · " + str(row.get("Laufzeit") or ""))
            or str(row.get("Laufzeit") or "") in {"Laufzeit nicht gespeichert", "Nicht hinterlegt"}
            else f"{row.get('item_name') or ''} · {row.get('Laufzeit')}"
        ),
        axis=1,
    )
    st.dataframe(
        df[["ts", "name", "Artikel / Laufzeit", "Laufzeit", "price", "status", "order_id"]
           + [c for c in ("gift_from", "gift_msg") if c in df]].sort_values("ts", ascending=False),
        hide_index=True, use_container_width=True,
    )
    with st.expander("🗑️ Bestellungen löschen"):
        lab = {r.order_id: f"{r.order_id} · {r.name} · {str(r.item_name)[:40]} · {r.price:.2f} € · {r.status}" for r in df.itertuples()}
        sel = st.multiselect("Bestellungen", list(lab), format_func=lab.get)
        rv = st.checkbox("Bei bezahlten Bestellungen auch die Freischaltung entziehen (z. B. Rückerstattung)")
        sure = st.checkbox("Ja, endgültig löschen")
        if st.button("🗑️ Löschen", disabled=not (sel and sure)):
            if rv:
                revoke_by_user = {}
                for code in sel:
                    order = orders.get(code) or {}
                    if isinstance(order, dict) and order.get("status") == "paid" and order.get("tid"):
                        revoke_by_user.setdefault(str(order["tid"]), set()).add(str(code))
                for tid, revoked_codes in revoke_by_user.items():
                    rebuild_user_entitlements(tid, exclude_orders=revoked_codes)
            for code in sel:
                order = orders.get(code) or {}
                release_credit(order)
                if isinstance(order, dict) and order.get("tid"):
                    db.reference(f"shop/licenses/{order['tid']}/{code}").delete()
                db.reference(f"shop/orders/{code}").delete()
            st.rerun()


def protected_games(tid, exclude=()):
    """Games, die durch andere bezahlte Bestellungen geschützt bleiben (Beta zählt nicht als Kauf)."""
    keep = set()
    orders = db.reference("shop/orders").get() or {}
    for order_id, order in orders.items() if isinstance(orders, dict) else ():
        if (isinstance(order, dict) and str(order.get("tid") or "") == str(tid)
                and order.get("status") == "paid" and order_id not in exclude):
            keep |= set(order.get("games", []))
    return keep


def rebuild_user_entitlements(tid, exclude_orders=()):
    """Rebuild effective rights from all remaining paid orders after a refund/revocation."""
    tid = str(tid or "").strip()
    excluded = {str(code) for code in exclude_orders}
    if not tid:
        return
    db.reference(f"shop/entitlements/{tid}").delete()
    db.reference(f"game_flags/streamers/{tid}/_features").delete()

    # Remove the legacy bool mirrors first; the remaining paid orders recreate only
    # Lifetime compatibility flags. Term licences remain feature records with expiry.
    flags_ref = db.reference(f"game_flags/streamers/{tid}")
    old_flags = flags_ref.get() or {}
    if isinstance(old_flags, dict):
        for game in GAME_FEATURES:
            flags_ref.child(game).delete()

    orders = db.reference("shop/orders").get() or {}
    if not isinstance(orders, dict):
        return
    for order_id, order in orders.items():
        if (str(order_id) in excluded or not isinstance(order, dict)
                or str(order.get("tid") or "") != tid or order.get("status") != "paid"
                or order.get("item") == "tourskip"):
            continue
        if isinstance(order.get("licenses"), list):
            _apply_order_license(order, str(order_id))
        elif _order_access_features(order):
            _apply_order_license(order, str(order_id), force_lifetime=True)


def set_beta(tid, name, games, scope, note):
    """Speichert nur den Beta-Tester-Status. Beta verleiht keine Shop-/Game-Lizenz."""
    db.reference(f"shop/beta/{tid}").set({
        "name": name, "games": list(games), "scope": scope, "note": note,
        "ts": {".sv": "timestamp"},
    })


def remove_beta(tid):
    """Entfernt nur den Beta-Status; bezahlte Lizenzen bleiben davon unberührt."""
    db.reference(f"shop/beta/{tid}").delete()


def admin_beta_panel(games, rows):
    migrate_all_legacy_paid_orders()
    st.subheader("🧪 Beta-Tester")
    st.caption("Der Beta-Status steuert ausschließlich den Zugang zu Beta-Builds und Tests. Er verleiht in v6.0.0 keine Shop- oder Game-Lizenzen. "
               "Game-Funktionen werden ausschließlich durch bezahlte Lizenzen oder eine aktive Free Week freigeschaltet.")
    names = {r["tid"]: r["name"] for r in rows}
    with st.form("beta"):
        sel = st.multiselect("Streamer (mehrere möglich)", list(names), format_func=names.get)
        scope = st.radio("Umfang", ["Alles (alle Games)", "Nur ausgewählte Games"], horizontal=True)
        gm = st.multiselect("Games (bei „Nur ausgewählte“)", list(games), format_func=lambda k: games[k])
        note = st.text_input("Notiz (z. B. testet die neue Arena)")
        if st.form_submit_button("🧪 Beta-Status setzen"):
            allg = scope.startswith("Alles")
            g = list(games) if allg else gm
            if not sel or not g:
                st.error("Bitte Streamer und (bei „Nur ausgewählte“) mindestens ein Game wählen.")
            else:
                for t in sel:
                    set_beta(t, names[t], g, "all" if allg else "some", note.strip())
                st.success(f"{len(sel)} Streamer als Beta-Tester gesetzt. Aktiv in der App nach ca. 1 Minute.")
    beta = db.reference("shop/beta").get() or {}
    if not beta:
        return
    st.dataframe(pd.DataFrame([{"Streamer": names.get(t, v.get("name", t)), "Umfang": "Alles" if v.get("scope") == "all" else ", ".join(games.get(g, g) for g in v.get("games", [])),
                                "Notiz": v.get("note", "")} for t, v in beta.items() if isinstance(v, dict)]), hide_index=True, use_container_width=True)
    rm = st.multiselect("Beta-Status entfernen bei", list(beta), format_func=lambda t: names.get(t, beta[t].get("name", t)))
    if st.button("Beta-Status entfernen", disabled=not rm):
        for t in rm:
            remove_beta(t)
        st.rerun()


def admin_coupon_panel():
    st.subheader("🎟️ Gutscheine & Partner-Codes")
    st.caption("**Prozent-Code**: X % Rabatt auf den Warenkorb (ideal für Partner). **Wert-Gutschein**: festes Guthaben, z. B. 19,99 €. "
               "Deckt er den ganzen Warenkorb, wird ohne Tip direkt freigeschaltet. Restguthaben bleibt für den nächsten Kauf erhalten.")
    cps = {k: v for k, v in (db.reference("shop/coupons").get() or {}).items() if isinstance(v, dict)}
    if cps:
        def wert(v):
            return f"{float(v.get('amount') or 0):.2f} € (Rest {float(v.get('balance') or 0):.2f} €)" if v.get("type") == "amount" else f"{v.get('percent')} %"
        cdf = pd.DataFrame([{"Code": k, "Typ": "Wert" if v.get("type") == "amount" else "Prozent", "Wert": wert(v), "Partner/Notiz": v.get("partner", ""),
                             "Benutzt": int(v.get("uses") or 0), "Limit": int(v.get("max_uses") or 0) or "∞", "Läuft ab": v.get("expires") or "–",
                             "Umsatz €": round(float(v.get("revenue") or 0), 2), "Aktiv": v.get("active", True)} for k, v in cps.items()])
        st.dataframe(cdf, hide_index=True, use_container_width=True)
        part = cdf[cdf["Partner/Notiz"] != ""].groupby("Partner/Notiz")[["Benutzt", "Umsatz €"]].sum()
        if not part.empty:
            st.markdown("**Partner-Übersicht**")
            st.dataframe(part, use_container_width=True)
    pick = st.selectbox("Code bearbeiten", ["➕ Neuer Code"] + list(cps))
    new, cur = pick.startswith("➕"), cps.get(pick, {})
    amt_mode = st.radio("Typ", ["Prozent-Rabatt", "Wert-Gutschein (€)"], index=1 if cur.get("type") == "amount" else 0,
                        horizontal=True, key=f"ctype_{pick}") != "Prozent-Rabatt"
    with st.form("coupon"):
        code = st.text_input("Code (A-Z, 0-9, - _). Leer = automatisch", value="" if new else pick, disabled=not new)
        partner = st.text_input("Partner / Notiz (optional)", value=cur.get("partner", ""))
        if amt_mode:
            val = st.number_input("Wert in €", 0.5, 1000.0, float(cur.get("amount") or 19.99), 0.5)
            bal = st.number_input("Restguthaben in €", 0.0, 1000.0, float(cur.get("balance", val) if not new else val), 0.5,
                                  help="Bei neuen Gutscheinen = Wert. Bei bestehenden: aktueller Rest.")
        else:
            val = st.number_input("Rabatt in %", 1, 90, int(cur.get("percent") or 10))
        mx = st.number_input("Max. Benutzungen (0 = unbegrenzt)", 0, 100000, int(cur.get("max_uses") or 0))
        exp = st.text_input("Läuft ab am (JJJJ-MM-TT, leer = nie)", value=cur.get("expires", ""))
        act = st.checkbox("Aktiv", value=cur.get("active", True))
        if st.form_submit_button("💾 Speichern"):
            key = (code if new else pick).strip().upper()
            if new and not key:
                base = "".join(ch for ch in partner.upper() if ch.isalnum())[:8]
                key = f"{base or ('GUT' if amt_mode else 'SDX')}{secrets.token_hex(2).upper()}" if amt_mode else f"{base or 'SDX'}{int(val)}"
            try:
                if exp.strip():
                    date.fromisoformat(exp.strip())
                bad = not key.replace("-", "").replace("_", "").isalnum()
            except ValueError:
                bad = True
            if bad:
                st.error("Code oder Datum ungültig (Datum: JJJJ-MM-TT).")
            elif new and key in cps:
                st.error(f"Den Code {key} gibt es schon.")
            else:
                d = {"type": "amount" if amt_mode else "percent", "partner": partner.strip(), "max_uses": int(mx), "expires": exp.strip(),
                     "active": act, "uses": int(cur.get("uses") or 0), "revenue": float(cur.get("revenue") or 0)}
                d.update({"amount": float(val), "balance": float(bal)} if amt_mode else {"percent": int(val)})
                db.reference(f"shop/coupons/{key}").update(d)
                st.success(f"Gespeichert: {key}")
                st.rerun()
    if not new and st.button("🗑️ Code löschen"):
        db.reference(f"shop/coupons/{pick}").delete()
        st.rerun()
