# StreamDex Plugin-Marktplatz

## Öffentliche Seiten

- Plugin-Übersicht: /?plugins=1
- Plugin-Detailseite: /?plugin=<plugin-id>

Die Startseite enthält zusätzlich einen Link zum Marktplatz. Die öffentliche Oberfläche liest nur marketplace/index; der Plugin-Quelltext wird nicht für die Anzeige geladen.

## Plugins veröffentlichen

Im Adminbereich unter Produkte → Plugin-Marktplatz eine Plugin-Python-Datei auswählen. Die Datei muss eine statische PLUGIN_INFO-Definition mit einer eindeutigen ID sowie eine Funktion register(api) enthalten.

Die Metadaten können im Adminbereich um Kategorie, Kurz- und Langbeschreibung, Funktionsliste, Kompatibilität, Voraussetzungen und Versionshinweise ergänzt werden. Eine neue Datei mit höherer Versionsnummer veröffentlicht ein Update. Der bisherige Code und die bisherigen Metadaten werden vor dem Ersetzen unter marketplace/releases/<id>/ archiviert.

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
