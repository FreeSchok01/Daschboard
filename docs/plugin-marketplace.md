# StreamDex Plugin-Marktplatz

## Öffentliche Seiten

- Plugin-Übersicht: /?plugins=1
- Plugin-Detailseite: /?plugin=<plugin-id>

Die Startseite enthält zusätzlich einen Link zum Marktplatz. Die öffentliche Oberfläche liest nur marketplace/index; der Plugin-Quelltext wird nicht für die Anzeige geladen.

## Plugins veröffentlichen

Im Adminbereich unter Produkte → Plugin-Marktplatz eine Plugin-Python-Datei auswählen. Die Datei muss eine statische PLUGIN_INFO-Definition mit einer eindeutigen ID sowie eine Funktion register(api) enthalten.

Die Metadaten können im Adminbereich um Kategorie, Kurz- und Langbeschreibung, Funktionsliste, Kompatibilität, Voraussetzungen und Versionshinweise ergänzt werden. Eine neue Datei mit höherer Versionsnummer veröffentlicht ein Update. Der bisherige Code und die bisherigen Metadaten werden vor dem Ersetzen unter marketplace/releases/<id>/ archiviert.

## SDXP-Dateiformat (Version 1)

Der Admin-Uploader akzeptiert Pluginpakete mit der Dateiendung .sdxp. Eine SDXP-v1-Datei ist ein ZIP-Archiv, das im Hauptverzeichnis genau diese zwei Dateien enthält:

- manifest.json
- plugin.py

Die manifest.json enthält mindestens:

    {
      "format": "sdxp",
      "format_version": 1,
      "id": "mein_plugin",
      "name": "Mein StreamDex Plugin",
      "version": "1.0.0",
      "entrypoint": "plugin.py"
    }

Zusätzlich können author, description, category, long_description, features, compatibility und requirements eingetragen werden. Die Plugin-ID und Versionsnummer müssen mit PLUGIN_INFO im plugin.py übereinstimmen. Der Python-Code braucht weiterhin register(api), weil StreamDex ihn beim Laden registriert.

Unter Windows: Lege manifest.json und plugin.py gemeinsam in einen Ordner, markiere beide Dateien, erstelle daraus ein ZIP-Archiv und benenne die ZIP-Datei anschließend in eine Datei mit der Endung .sdxp um. Wichtig: Die beiden Dateien müssen direkt im Archiv-Hauptverzeichnis liegen, nicht in einem zusätzlichen Unterordner.

Das Adminformular bietet auch eine herunterladbare SDXP-Vorlage. Das Paketlimit beträgt 10 MB, die manifest.json darf höchstens 64 KB und plugin.py höchstens 200 KB groß sein. Andere Dateien, verschachtelte Pfade und verschlüsselte ZIP-Einträge werden in SDXP v1 abgelehnt.

Die SDXP-Hülle wird beim Veröffentlichen geprüft und geöffnet. Der extrahierte plugin.py-Quelltext wird weiterhin an den bestehenden marketplace/code/<id>-Pfad geliefert, damit vorhandene StreamDex-Clients nicht auf ein neues Downloadformat umgestellt werden müssen.

## Bilder hochladen

Bilddateien werden vor dem Upload auf maximal 1600 × 1200 Pixel verkleinert und als JPEG optimiert. Unterstützt werden JPG, PNG und WEBP bis 5 MB je Upload. Pro Plugin sind bis zu sechs Screenshots möglich.

Für direkte Uploads muss der Firebase-Storage-Bucket als Streamlit Secret hinterlegt sein:

    firebase_storage_bucket = "DEIN-PROJEKT.firebasestorage.app"

Bei älteren Firebase-Projekten kann der Bucket stattdessen auf .appspot.com enden. Der Wert muss exakt dem Namen des Buckets in Firebase entsprechen. Alternativ kann im Veröffentlichungsformular eine HTTPS-Adresse für das Titelbild eingetragen werden.

Die Storage-Dateien erhalten Firebase-Download-Tokens; in Realtime Database werden ausschließlich die Bild-URLs gespeichert. Alte Bilder werden bei einem Austausch nicht automatisch gelöscht, damit bereits veröffentlichte Ansichten und Versionen nicht unerwartet kaputtgehen.

## Datenstruktur

- marketplace/index/<id>: öffentliche Plugin-Metadaten
- marketplace/code/<id>: aktuell veröffentlichter Plugin-Code (bestehender Client-Pfad)
- marketplace/releases/<id>/<push-key>: archivierter Code und Metadaten vorheriger Versionen

Das Entfernen eines Plugins nimmt nur den aktuellen Eintrag aus dem öffentlichen Katalog und entfernt den aktiven Code. Das Versionsarchiv bleibt für die Administration erhalten.
