# StreamDex Plugin-Marktplatz

## Öffentliche Seiten

- Plugin-Übersicht: `/?plugins=1`
- Plugin-Detailseite: `/?plugin=<plugin-id>`

Die öffentliche Oberfläche liest nur freigegebene Plugin-Metadaten. Bei originalen SDXP1G-Paketen wird auf der Detailseite zusätzlich die unveränderte Paketdatei zum Download angeboten.

## Originales SDXP1G-Format

Der Admin-Uploader akzeptiert die originalen StreamDex-Dateien mit der Endung `.sdxp` und dem binären Dateikopf `SDXP1G` (wie beispielsweise `raidmatch.sdxp`).

- Die Datei wird bytegenau und unverändert in Firebase Storage abgelegt.
- Es wird nichts entpackt, umbenannt, entschlüsselt oder am Inhalt verändert.
- Die Paketdatei wird mit SHA-256-Prüfsumme und Dateigröße in der Versionsmetadaten gespeichert.
- Auf der öffentlichen Plugin-Detailseite wird ein direkter Download der Originaldatei angezeigt.
- Plugin-ID, Versionsnummer, Anzeigename, Autor und Beschreibung werden im Adminformular gepflegt. Die Plugin-ID wird zunächst aus dem Dateinamen vorgeschlagen (z. B. `raidmatch.sdxp` → `raidmatch`).
- Da SDXP1G hier als binäres Paket behandelt wird, kann das Dashboard den enthaltenen Code nicht automatisch anzeigen oder statisch prüfen. Nur Pakete aus vertrauenswürdiger Quelle veröffentlichen.

Das Paketlimit beträgt 10 MB. Für die Speicherung muss Firebase Storage in Streamlit Secrets konfiguriert sein:

```toml
firebase_storage_bucket = "DEIN-PROJEKT.firebasestorage.app"
```

Der Bucketname muss exakt dem in Firebase verwendeten Namen entsprechen. Ältere Projekte können stattdessen einen Bucket mit der Endung `.appspot.com` verwenden.

## Älteres ZIP-Python-Format

Für bestehende Python-Plugins wird das bisherige ZIP-Format weiterhin akzeptiert. Es enthält im Archiv-Hauptverzeichnis genau:

- `manifest.json`
- `plugin.py`

Die `manifest.json` enthält mindestens:

```json
{
  "format": "sdxp",
  "format_version": 1,
  "id": "mein_plugin",
  "name": "Mein StreamDex Plugin",
  "version": "1.0.0",
  "entrypoint": "plugin.py"
}
```

Die Plugin-ID und Versionsnummer müssen mit `PLUGIN_INFO` im `plugin.py` übereinstimmen. Der Python-Code braucht weiterhin `register(api)`. Die Adminseite bietet eine ausdrücklich als Legacy gekennzeichnete ZIP-Vorlage an.

## Versionen und Bilder

Eine neue Veröffentlichung archiviert den vorherigen Metadatensatz und die bisherige Version unter `marketplace/releases/<id>/`. Beim Austausch eines SDXP1G-Pakets bleibt der vorherige Storage-Downloadlink in der archivierten Versionsmetadaten erhalten.

Titelbild und bis zu sechs Screenshots können getrennt hochgeladen werden. Bilddateien werden vor dem Upload optimiert; SDXP-Paketdateien dagegen nicht verändert.

## Datenstruktur

- `marketplace/index/<id>`: öffentliche Plugin-Metadaten und aktueller SDXP1G-Downloadlink
- `marketplace/code/<id>`: bisheriger Python-Quelltext-Endpunkt für kompatible ältere Plugins
- `marketplace/releases/<id>/<push-key>`: archivierte Metadaten und bisherige Versionen
- Firebase Storage `marketplace/packages/<id>/`: originale SDXP1G-Dateien
