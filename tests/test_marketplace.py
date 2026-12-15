"""Regression tests for the public and administrative plugin marketplace."""
import copy
import io
import json
import zipfile

import pytest

import admin_marketplace
import public_marketplace


class MemoryDatabase:
    def __init__(self):
        self.root = {}
        self.counter = 0

    def reference(self, path=""):
        return MemoryReference(self, str(path).strip("/"))

    def get(self, path):
        value = self.root
        for part in [part for part in path.split("/") if part]:
            if not isinstance(value, dict) or part not in value:
                return None
            value = value[part]
        return copy.deepcopy(value)

    def set(self, path, value):
        parts = [part for part in path.split("/") if part]
        parent = self.root
        for part in parts[:-1]:
            if not isinstance(parent.get(part), dict):
                parent[part] = {}
            parent = parent[part]
        if parts:
            parent[parts[-1]] = copy.deepcopy(value)


class MemoryReference:
    def __init__(self, database, path):
        self.database = database
        self.path = path

    def get(self):
        return self.database.get(self.path)

    def set(self, value):
        self.database.set(self.path, value)

    def delete(self):
        parts = [part for part in self.path.split("/") if part]
        parent = self.database.root
        for part in parts[:-1]:
            if not isinstance(parent, dict) or part not in parent:
                return
            parent = parent[part]
        if parts and isinstance(parent, dict):
            parent.pop(parts[-1], None)

    def push(self, value):
        self.database.counter += 1
        key = f"release_{self.database.counter}"
        self.database.set(f"{self.path}/{key}", value)
        return MemoryReference(self.database, f"{self.path}/{key}")


@pytest.fixture
def memory_db(monkeypatch):
    database = MemoryDatabase()
    monkeypatch.setattr(admin_marketplace, "db", database)
    monkeypatch.setattr(public_marketplace, "db", database)
    monkeypatch.setattr(admin_marketplace, "write_admin_audit", lambda *args, **kwargs: None)
    return database


def plugin_code(version, description="A plugin"):
    return (
        "PLUGIN_INFO = {"
        "'id': 'weather_panel', "
        f"'name': 'Weather Panel', 'version': '{version}', "
        f"'description': '{description}'"
        "}\n\n"
        "def register(api):\n"
        "    return None\n"
    )


def make_sdxp(code, manifest_overrides=None):
    info, errors = admin_marketplace.validate_plugin_code(code)
    assert errors == []
    manifest = {
        "format": "sdxp",
        "format_version": 1,
        "id": info["id"],
        "name": info.get("name", info["id"]),
        "version": info["version"],
        "author": "Test Dev",
        "description": "Test description",
        "category": "Sonstiges",
        "entrypoint": "plugin.py",
    }
    manifest.update(manifest_overrides or {})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("plugin.py", code)
    return io.BytesIO(output.getvalue())


def test_sdxp_package_reads_manifest_and_plugin_source():
    code = plugin_code("1.0.0")
    upload = make_sdxp(code, {"features": ["One", "Two"], "compatibility": "StreamDex 6"})

    parsed_code, info, manifest = admin_marketplace.read_sdxp_package(upload)

    assert parsed_code == code
    assert info["id"] == "weather_panel"
    assert manifest["format_version"] == 1
    assert manifest["features"] == ["One", "Two"]
    assert manifest["compatibility"] == "StreamDex 6"


def test_sdxp_package_rejects_mismatched_identity_or_version():
    with pytest.raises(ValueError, match="Plugin-ID"):
        admin_marketplace.read_sdxp_package(
            make_sdxp(plugin_code("1.0.0"), {"id": "another_plugin"})
        )
    with pytest.raises(ValueError, match="Version"):
        admin_marketplace.read_sdxp_package(
            make_sdxp(plugin_code("1.0.0"), {"version": "2.0.0"})
        )


def test_sdxp_package_rejects_unexpected_files_and_non_zip():
    bad = io.BytesIO()
    with zipfile.ZipFile(bad, "w") as archive:
        archive.writestr("manifest.json", "{}")
        archive.writestr("plugin.py", plugin_code("1.0.0"))
        archive.writestr("../outside.txt", "no")
    with pytest.raises(ValueError, match="genau manifest.json und plugin.py"):
        admin_marketplace.read_sdxp_package(io.BytesIO(bad.getvalue()))
    with pytest.raises(ValueError, match="kein gültiges SDXP-Paket"):
        admin_marketplace.read_sdxp_package(io.BytesIO(b"not a zip archive"))


def test_sdxp_template_is_a_valid_package():
    template = io.BytesIO(admin_marketplace.build_sdxp_template())
    code, info, manifest = admin_marketplace.read_sdxp_package(template)

    assert info["id"] == "mein_plugin"
    assert info["version"] == "1.0.0"
    assert manifest["entrypoint"] == "plugin.py"


def test_plugin_validator_requires_metadata_and_register():
    info, errors = admin_marketplace.validate_plugin_code(plugin_code("1.0.0"))
    assert errors == []
    assert info["id"] == "weather_panel"
    assert info["version"] == "1.0.0"

    _, errors = admin_marketplace.validate_plugin_code("PLUGIN_INFO = {'id': 'weather_panel'}")
    assert any("register(api)" in error for error in errors)


def test_publishing_new_version_archives_previous_code_and_metadata(memory_db):
    first = plugin_code("1.0.0", "Initial release")
    second = plugin_code("1.1.0", "Improved release")

    admin_marketplace.publish_plugin(
        first, "Dev", "Weather preview", "Admin",
        {
            "category": "Analyse",
            "long_description": "Displays current weather.",
            "features": ["Temperature", "Wind"],
            "changelog": "First release",
            "cover_image": "https://cdn.example.test/weather.jpg",
        },
    )
    admin_marketplace.publish_plugin(
        second, "Dev", "Updated weather preview", "Admin",
        {
            "category": "Analyse",
            "long_description": "Displays more weather data.",
            "features": ["Temperature", "Wind", "Humidity"],
            "changelog": "Added humidity",
        },
    )

    current = memory_db.get("marketplace/index/weather_panel")
    assert current["version"] == "1.1.0"
    assert current["changelog"] == "Added humidity"
    assert current["features"][-1] == "Humidity"
    assert memory_db.get("marketplace/code/weather_panel") == second

    releases = memory_db.get("marketplace/releases/weather_panel")
    assert len(releases) == 1
    archived = next(iter(releases.values()))
    assert archived["version"] == "1.0.0"
    assert archived["code"] == first
    assert archived["meta"]["long_description"] == "Displays current weather."


def test_metadata_edit_does_not_change_code_version(memory_db):
    code = plugin_code("2.0.0")
    admin_marketplace.publish_plugin(code, "Dev", "Short text")
    admin_marketplace.update_plugin_metadata(
        "weather_panel",
        {
            "name": "Weather Plus",
            "features": ["Forecast", "Alerts"],
            "cover_image": "http://insecure.example.test/image.png",
        },
    )

    current = memory_db.get("marketplace/index/weather_panel")
    assert current["name"] == "Weather Plus"
    assert current["version"] == "2.0.0"
    assert current["cover_image"] == ""
    assert current["features"] == ["Forecast", "Alerts"]
    assert memory_db.get("marketplace/code/weather_panel") == code
    assert memory_db.get("marketplace/releases/weather_panel") is None


def test_public_listing_reads_public_metadata_and_filters_invalid_ids(memory_db):
    memory_db.set("marketplace/index/weather_panel", {
        "name": "Weather Panel", "version": "1.1.0", "category": "Analyse",
        "published_ms": 200, "cover_image": "https://cdn.example.test/cover.jpg",
        "screenshots": ["https://cdn.example.test/screen.jpg", "javascript:alert(1)"],
        "features": ["Forecast"],
    })
    memory_db.set("marketplace/index/../unsafe", {"name": "Bad entry"})
    memory_db.set("marketplace/code/weather_panel", "SECRET PLUGIN SOURCE")

    plugins = public_marketplace.load_public_plugins()

    assert len(plugins) == 1
    assert plugins[0]["id"] == "weather_panel"
    assert plugins[0]["cover_image"] == "https://cdn.example.test/cover.jpg"
    assert plugins[0]["screenshots"] == ["https://cdn.example.test/screen.jpg"]
    assert "SECRET PLUGIN SOURCE" not in str(plugins)


def test_unpublish_removes_active_plugin_but_keeps_release_archive(memory_db):
    admin_marketplace.publish_plugin(plugin_code("1.0.0"), "Dev", "Description")
    admin_marketplace.publish_plugin(plugin_code("1.1.0"), "Dev", "Updated")
    admin_marketplace.unpublish_plugin("weather_panel")

    assert memory_db.get("marketplace/index/weather_panel") is None
    assert memory_db.get("marketplace/code/weather_panel") is None
    releases = memory_db.get("marketplace/releases/weather_panel")
    assert len(releases) == 2
    assert {item["version"] for item in releases.values()} == {"1.0.0", "1.1.0"}
    assert any(item.get("reason") == "unpublished" for item in releases.values())
