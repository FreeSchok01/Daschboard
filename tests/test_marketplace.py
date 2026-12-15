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


class FakeUpload:
    def __init__(self, data, name="raidmatch.sdxp"):
        self._data = data
        self.name = name

    def getvalue(self):
        return self._data


def test_sdxp1g_binary_package_is_recognized_and_preserved():
    raw = b"SDXP1G" + bytes(range(256)) * 8
    package = admin_marketplace.read_sdxp1g_package(FakeUpload(raw))

    assert package["data"] == raw
    assert package["filename"] == "raidmatch.sdxp"
    assert package["suggested_id"] == "raidmatch"
    assert package["size"] == len(raw)
    assert package["sha256"] == __import__("hashlib").sha256(raw).hexdigest()


def test_sdxp1g_binary_package_rejects_unknown_header():
    with pytest.raises(ValueError, match="SDXP1G-Dateikopf"):
        admin_marketplace.read_sdxp1g_package(FakeUpload(b"NOTSDXP" + b"x" * 40))


def test_publish_sdxp1g_archives_previous_package_and_keeps_original_download(monkeypatch, memory_db):
    def fake_store(upload, plugin_id, version):
        raw = upload.getvalue()
        return {
            "package_url": f"https://firebasestorage.googleapis.com/v0/b/demo/o/{plugin_id}-{version}.sdxp?alt=media&token=x",
            "package_name": f"{plugin_id}-{version}.sdxp",
            "package_sha256": __import__("hashlib").sha256(raw).hexdigest(),
            "package_size": len(raw),
            "package_format": "SDXP1G",
        }

    monkeypatch.setattr(admin_marketplace, "upload_plugin_package", fake_store)
    first = FakeUpload(b"SDXP1G" + b"first")
    second = FakeUpload(b"SDXP1G" + b"second")

    admin_marketplace.publish_sdxp_binary(
        first, "raidmatch", "1.0.0", "FreeSchok", "RaidMatch Plugin",
        details={"name": "RaidMatch", "category": "Community", "features": ["Raids"]},
    )
    admin_marketplace.publish_sdxp_binary(
        second, "raidmatch", "1.1.0", "FreeSchok", "RaidMatch Plugin",
        details={"name": "RaidMatch", "category": "Community", "features": ["Raids", "Teams"]},
    )

    current = memory_db.get("marketplace/index/raidmatch")
    assert current["version"] == "1.1.0"
    assert current["plugin_format"] == "SDXP1G"
    assert current["package_format"] == "SDXP1G"
    assert current["package_url"].endswith("raidmatch-1.1.0.sdxp?alt=media&token=x")
    assert memory_db.get("marketplace/code/raidmatch") is None
    archived = memory_db.get("marketplace/releases/raidmatch")
    assert len(archived) == 1
    old_release = next(iter(archived.values()))
    assert old_release["version"] == "1.0.0"
    assert old_release["meta"]["package_url"].endswith("raidmatch-1.0.0.sdxp?alt=media&token=x")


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


def test_public_listing_provides_only_firebase_package_download_urls(memory_db):
    memory_db.set("marketplace/index/raidmatch", {
        "name": "RaidMatch", "version": "1.0.0",
        "package_url": "https://firebasestorage.googleapis.com/v0/b/demo/o/raidmatch.sdxp?alt=media&token=x",
        "package_name": "raidmatch.sdxp", "package_size": 1024, "package_format": "SDXP1G",
    })
    memory_db.set("marketplace/index/unsafe_plugin", {
        "name": "Unsafe link", "package_url": "https://evil.example/raidmatch.sdxp",
    })

    plugins = public_marketplace.load_public_plugins()
    by_id = {plugin["id"]: plugin for plugin in plugins}

    assert by_id["raidmatch"]["package_url"].startswith("https://firebasestorage.googleapis.com/")
    assert by_id["raidmatch"]["package_name"] == "raidmatch.sdxp"
    assert by_id["raidmatch"]["package_size"] == 1024
    assert by_id["unsafe_plugin"]["package_url"] == ""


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



def test_sdxp_upload_uses_github_release_without_firebase_storage(monkeypatch):
    raw = b"SDXP1G" + bytes(range(128))
    upload = FakeUpload(raw, "raidmatch.sdxp")
    captured = {}

    monkeypatch.setattr(
        admin_marketplace,
        "_github_storage_config",
        lambda: ("test-token", "FreeSchok01/Daschboard"),
    )

    def fake_asset(payload, tag, filename, content_type, title, body):
        captured.update({
            "payload": bytes(payload),
            "tag": tag,
            "filename": filename,
            "content_type": content_type,
        })
        return (
            "https://github.com/FreeSchok01/Daschboard/releases/download/"
            f"{tag}/{filename}"
        )

    monkeypatch.setattr(admin_marketplace, "_upload_github_release_asset", fake_asset)

    result = admin_marketplace.upload_plugin_package(upload, "raidmatch", "1.0.0")

    assert captured["payload"] == raw
    assert captured["filename"] == "raidmatch.sdxp"
    assert captured["content_type"] == "application/vnd.streamdex.sdxp"
    assert captured["tag"].startswith("streamdex-sdxp-raidmatch-1.0.0-")
    assert result["package_url"].startswith(
        "https://github.com/FreeSchok01/Daschboard/releases/download/"
    )
    assert result["package_storage"] == "github_release"
    assert result["package_sha256"] == __import__("hashlib").sha256(raw).hexdigest()


def test_public_marketplace_accepts_github_release_asset_urls():
    valid = (
        "https://github.com/FreeSchok01/Daschboard/releases/download/"
        "streamdex-sdxp-raidmatch-1.0.0-abcd1234/raidmatch.sdxp"
    )
    invalid = "https://github.com/FreeSchok01/Daschboard/blob/main/raidmatch.sdxp"

    assert public_marketplace._safe_package_url(valid) == valid
    assert public_marketplace._safe_package_url(invalid) == ""
    assert public_marketplace._safe_package_url("http://github.com/a/b/releases/download/x/y.sdxp") == ""



def test_github_403_reports_real_github_message_and_required_permissions(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        admin_marketplace,
        "_github_storage_config",
        lambda: ("fake-token-not-used", "FreeSchok01/Daschboard"),
    )
    response = SimpleNamespace(
        status_code=403,
        reason_phrase="Forbidden",
        headers={
            "X-Accepted-GitHub-Permissions": "contents=write",
            "X-RateLimit-Remaining": "4999",
        },
        json=lambda: {
            "message": "Resource not accessible by personal access token",
            "documentation_url": "https://docs.github.com/rest/releases/releases",
        },
    )
    monkeypatch.setattr(admin_marketplace.httpx, "request", lambda *args, **kwargs: response)

    with pytest.raises(RuntimeError) as error:
        admin_marketplace._github_api_request(
            "POST", "https://api.github.com/repos/FreeSchok01/Daschboard/releases",
            expected=(201,), json={"tag_name": "test"},
        )

    message = str(error.value)
    assert "HTTP 403" in message
    assert "Resource not accessible by personal access token" in message or "diesen Repository-Endpunkt" in message
    assert "contents=write" in message
    assert "POST /repos/FreeSchok01/Daschboard/releases" in message
    assert "fake-token-not-used" not in message


def test_github_403_distinguishes_rate_limit(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        admin_marketplace,
        "_github_storage_config",
        lambda: ("fake-token-not-used", "FreeSchok01/Daschboard"),
    )
    response = SimpleNamespace(
        status_code=403,
        reason_phrase="Forbidden",
        headers={
            "X-RateLimit-Remaining": "0",
            "Retry-After": "30",
        },
        json=lambda: {"message": "API rate limit exceeded"},
    )
    monkeypatch.setattr(admin_marketplace.httpx, "request", lambda *args, **kwargs: response)

    with pytest.raises(RuntimeError, match="API rate limit exceeded"):
        admin_marketplace._github_api_request(
            "POST", "https://api.github.com/repos/FreeSchok01/Daschboard/releases",
            expected=(201,), json={"tag_name": "test"},
        )
