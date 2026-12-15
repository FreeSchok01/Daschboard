# StreamDex Plugin-Marktplatz

## Öffentliche Seiten

- Plugin-Übersicht: `/?plugins=1`
- Plugin-Detailseite: `/?plugin=<plugin-id>`

Die öffentliche Oberfläche liest nur freigegebene Plugin-Metadaten. Bei originalen SDXP1G-Paketen wird auf der Detailseite zusätzlich die unveränderte Paketdatei zum Download angeboten.

## Originales SDXP1G-Format

Der Admin-Uploader akzeptiert die originalen StreamDex-Dateien mit der Endung `.sdxp` und dem binären Dateikopf `SDXP1G` (wie beispielsweise `raidmatch.sdxp`).

- Die Datei wird bytegenau und unverändert als Asset in einem öffentlichen GitHub-Release gespeichert.
- Es wird nichts entpackt, umbenannt, entschlüsselt oder am Inhalt verändert.
- Pro Plugin-Version und SHA-256-Prüfsumme wird ein eigenes Release-Tag angelegt. Dadurch können Updates auch dann gespeichert werden, wenn der ursprüngliche Dateiname gleich bleibt.
- Die Paketdatei wird mit SHA-256-Prüfsumme, Dateigröße, Release-Tag und öffentlicher Download-URL in Firebase Realtime Database gespeichert.
- Auf der öffentlichen Plugin-Detailseite wird ein direkter Download der Originaldatei angezeigt.
- Plugin-ID, Versionsnummer, Anzeigename, Autor und Beschreibung werden im Adminformular gepflegt. Die Plugin-ID wird zunächst aus dem Dateinamen vorgeschlagen (z. B. `raidmatch.sdxp` → `raidmatch`).
- Da SDXP1G hier als binäres Paket behandelt wird, kann das Dashboard den enthaltenen Code nicht automatisch anzeigen oder statisch prüfen. Nur Pakete aus vertrauenswürdiger Quelle veröffentlichen.

Das Paketlimit beträgt 10 MB. Für Uploads muss in Streamlit Secrets ein GitHub Fine-grained Personal Access Token hinterlegt sein:

```toml
[github]
token = "github_pat_DEIN_TOKEN"
repository = "FreeSchok01/Daschboard"
```

Erstelle das Token auf GitHub mit Zugriff nur auf das Repository `FreeSchok01/Daschboard` und der Repository-Berechtigung **Contents: Read and write**. Das Token bleibt serverseitig in Streamlit Secrets und wird weder in der öffentlichen Pluginseite noch in den Download-Metadaten ausgegeben. GitHub benötigt für das Erstellen von Releases diese Contents-Schreibberechtigung. <https://docs.github.com/en/rest/releases/releases>

Firebase Realtime Database bleibt die Datenbank für Plugin-Metadaten, aktuelle Versionen und Versionshistorien. Firebase Storage ist für den Paket-Upload nicht mehr erforderlich. Bereits gespeicherte Firebase-Storage-Downloadlinks bleiben weiterhin gültig.

Titelbilder und Screenshots können ebenfalls als GitHub-Release-Assets hochgeladen werden. Alternativ kann eine öffentliche HTTPS-Bild-URL angegeben werden.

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

Eine neue Veröffentlichung archiviert den vorherigen Metadatensatz und die bisherige Version unter `marketplace/releases/<id>/`. Beim Austausch eines SDXP1G-Pakets bleibt der vorherige GitHub-Release-Downloadlink in den archivierten Versionsmetadaten erhalten.

Titelbild und bis zu sechs Screenshots können getrennt hochgeladen werden. Bilddateien werden vor dem Upload optimiert und als Assets im stabilen Plugin-Bilder-Release abgelegt; SDXP-Paketdateien werden dagegen nicht verändert.

## Datenstruktur

- `marketplace/index/<id>`: öffentliche Plugin-Metadaten und aktueller SDXP1G-Downloadlink
- `marketplace/code/<id>`: bisheriger Python-Quelltext-Endpunkt für kompatible ältere Plugins
- `marketplace/releases/<id>/<push-key>`: archivierte Metadaten und bisherige Versionen
- GitHub-Releases `streamdex-sdxp-<id>-<version>-<sha>`: originale SDXP1G-Dateien
- GitHub-Release `streamdex-marketplace-assets-<id>`: optimierte Titelbilder und Screenshots
