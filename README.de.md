# ESP-RTK – Kurzanleitung

ESP-RTK ist eine MicroPython-Firmware für ein kompaktes RTK-Feldgerät aus
ESP32-S3 und Quectel-LC29H-Empfänger. Es empfängt NTRIP-Korrekturdaten über
WLAN, zeigt die Messqualität im lokalen Webportal und gibt NMEA über
Bluetooth LE oder TCP aus. Projekte, Linien und Objektpunkte werden auf dem
Gerät gespeichert und als GeoJSON, CSV oder Sicherung exportiert. Eigene
Messpunkte und aus GeoJSON eingelesene Ziele lassen sich im Feld abstecken.

Aktuelle Firmware: **V17.1.0**

Diese Seite ist die deutsche Kurzanleitung für Anwenderinnen und Anwender.
Installation, Hardware, Schnittstellen und alle technischen Angaben stehen in
der englischen Dokumentation, beginnend mit [README.md](README.md).

## In sechs Schritten starten

1. Gerät einschalten und den Start abwarten.
2. Den WLAN-QR-Code auf dem Geräteetikett scannen. Ist das Einrichtungs-WLAN
   nicht sichtbar, RST drücken und danach die **BOOT-Taste drei Sekunden**
   halten. Das Einrichtungsnetz heißt nach dem Gerät, zum Beispiel
   `RTK-A1B2C3-SETUP`, und das Portal antwortet unter `http://192.168.4.1/`.
3. Das Captive Portal öffnet die Feldapp; mit dem Gerätecode vom Etikett
   anmelden. Kann das Captive-Portal-Fenster des Smartphones die Feldapp nicht
   ausführen, `http://192.168.4.1/` im Browser mit aktiviertem JavaScript öffnen.
4. Unter **Gerät → Verbindungen** WLAN und NTRIP einrichten, die Änderungen
   prüfen und speichern.
5. Unter **Feld → Feldeinrichtung** Antennenhöhe und Bezugsrahmen des
   Korrekturdienstes eintragen.
6. Nach dem Verbinden `http://<hostname>.local/` öffnen, zum Beispiel
   `http://rtk-a1b2c3.local/`. Wird `.local` von Router oder Hotspot nicht
   aufgelöst, stattdessen die aktuelle IP-Adresse verwenden.

Das Portal arbeitet lokal und ohne Cloud. Es verwendet HTTP, nicht HTTPS.
Die Feldapp unterstützt Deutsch, Englisch und Polnisch. Die Sprache lässt sich
bei der Anmeldung oder unter **Gerät → Anzeige** umstellen. Dort
lässt sich die Darstellung wählen: Automatisch (folgt Smartphone oder
Computer), Hell, Dunkel oder Kontrast. Auf den Seiten Feld und Gerät
kommen die Live-Daten über einen ständig offenen Datenstrom statt durch
wiederholte Abfragen. [Aktuelle Bildschirmfotos der V17.1.0](README.md#screenshots)
zeigen die mobile Oberfläche, die Desktop-Ansicht und die polnische Anmeldung.

## Messen im Feld

Das Portal hat drei Bereiche: **Feld** · **Projekte** · **Gerät**.
Unter **Feld** wechselst du zwischen **Messen** und **Abstecken**.
**Messen** zeigt, ob eine Messung gerade zulässig ist und warum nicht.
Das aktive Projekt steht im Kopf der Seite. Messmethode, Messregeln,
Antennenhöhe und Bezugsrahmen findest du unter **Feld → Feldeinrichtung**.
**Projekte** verwaltet Linien, Objektpunkte, Karte, Export und Archiv.
Unter **Gerät** findest du **Status** (mit Protokoll), **Verbindungen**,
**Zugang**, **Anzeige** und **Wartung** (Konfigurationssicherung,
Wiederherstellung und Neustart).

Vor einer präzisen Messung:

1. Antenne stabil, senkrecht und mit freier Sicht zum Himmel aufstellen.
2. Auf **RTK FIXED** und die erteilte Messfreigabe warten.
3. Projekt auswählen oder anlegen und eine Linie starten.
4. Unter **Feld → Feldeinrichtung** Sofortmessung, Mittelung über 5 oder
   10 Messungen oder **bis Messwerte OK** wählen; die Messmethode gilt
   geräteweit, in jedem Browser.
5. Die Qualitätswerte des aufgenommenen Punktes prüfen und das Projekt
   sichern.

Ab Werk verlangt die Messfreigabe einen RTK-FIXED-Fix, mindestens
10 Satelliten, HDOP höchstens 1,5, höchstens 5,0 Sekunden alte Korrekturen,
höchstens 0,05 m Streuung der Einzelmessungen sowie GST-Standardabweichungen
von höchstens 0,05 m horizontal und 0,10 m vertikal. Die Betriebsart „bis
Messwerte OK" bewertet ein gleitendes Fenster aus 5 Messungen. Alle Grenzwerte
sind im angemeldeten Portal (**Feld → Feldeinrichtung → Messregeln**) änderbar und auf die Werkswerte zurücksetzbar.

### Genauigkeit und Datenbasis

Seit V15.9.0 (erstmals veröffentlicht mit V16.0.0) werden Positionen als
exakte Ganzzahlen (1e-8 Grad, Höhen in
Millimetern) aus dem Text des Empfängers gespeichert und in Sicherungen
geschrieben; GeoJSON und CSV geben dieselben Werte als exakte Dezimalgrad und
Meter aus. Der Grund ist, dass der Standard-Float von MicroPython nur 32 Bit
breit ist und einen Breitengrad nur auf etwa 0,4 m auflöst. Punkte, die eine ältere Firmware aufgenommen hat,
werden beim Laden umgewandelt, als `legacy_float32` markiert und bleiben auf
diesem groben Raster; wo die Position zählt, neu messen. Dateien, die
V15.9.0 geschrieben hat, kann eine ältere Firmware nicht lesen; vor einem
Downgrade sichern.

Jeder Fix trägt sein Alter, und ein veralteter Fix wird für Messungen
abgelehnt. Die Korrekturdaten haben drei verschiedene Alter (Eingangsalter,
Epochenalter und das GGA-Korrekturalter des Empfängers), und der Empfänger
kann bei alten Korrekturen weiter RTK FIXED melden: einen Punkt daher nach dem
Urteil der Messfreigabe und den gespeicherten Qualitätswerten beurteilen, nicht
nach der Fix-Anzeige. Die gespeicherte Höhe ist die Höhe des Phasenzentrums der
Antenne über dem mittleren Meeresniveau; vor dem Messen in der Feldeinrichtung Antennenhöhe und
Bezugsrahmen des Korrekturdienstes eintragen und pro Projekt einen Rahmen
verwenden. Aufnahmezeiten zählen ab dem Jahr 2000 und werden mit einer
abgeleiteten UTC-Zeit exportiert. Die übrigen Grenzen stehen in den
[Known limitations](docs/known-limitations.md) (englisch).

### Absteckung

Unter **Feld** zu **Abstecken** wechseln und **Messpunkte als Ziele
übernehmen** wählen. Die gespeicherten Objektpunkte des aktiven Projekts
bleiben unverändert und die Führung öffnet das erste offene Ziel. Die gleiche
Aktion steht im Projekt unter **Abstecken** bereit. Linien-Stützpunkte und
bereits erfasste Absteckkontrollen werden nicht übernommen.

Für externe Ziele im Projekt **Abstecken → GeoJSON importieren** wählen. Der Browser
prüft sie und zeigt eine Vorschau, in der Teile und Stützpunkte ausgewählt
werden; nur die gewählten Ziele gehen an das Gerät, das sie erneut prüft (bis
zu 4 Sätze je Projekt, 500 Ziele je Satz, 128 KiB je Import). Die Führung
braucht das aktive Projekt (**Zum Abstecken aktivieren**) und einen Fix: Die
Suchansicht zeigt eine genordete Karte. Innerhalb des Feinradius (ab Werk 5 m)
zeigt die Feinansicht ein Raster, einen Richtungspfeil und die Restdistanz,
die einmal pro Sekunde aktualisiert werden. Ein Ziel bestätigen, wenn das Gerät es innerhalb der Toleranz
(ab Werk 0,1 m) als bereit meldet, oder als **Vor Ort gefunden** erfassen;
Ziele lassen sich auch überspringen und wieder öffnen. Jede Bestätigung wird
als Messpunkt vom Typ „Absteckkontrolle“ gespeichert, und die
Absteckübersicht exportiert den Stand aller Ziele als GeoJSON oder CSV.

Das Gerät hat keinen Kompass. Karte und Feinraster sind daher genordet.
Absteck-Sätze sind nicht Teil der Messdaten-Sicherung; die ursprünglichen
GeoJSON-Dateien aufbewahren.

## Hilfe und Wiederherstellung

- **Portal nicht erreichbar:** WLAN des Smartphones prüfen, `.local` durch die
  aktuelle IP-Adresse ersetzen oder das Einrichtungs-WLAN erzwingen.
- **Einrichtungsmodus:** RST drücken und **BOOT drei Sekunden** halten. Wird
  BOOT schon beim Einschalten gehalten, startet der Chip stattdessen im
  ROM-Bootloader und die Firmware läuft gar nicht.
- **Keine Messfreigabe:** die Checkliste unter **Feld → Messen** von oben nach
  unten abarbeiten oder „Warum nicht?“ öffnen, besonders Korrekturstrom, RTK FIXED, ruhige Antenne und GST.
- **Bluetooth verbindet nicht:** die vorhandene Kopplung auf dem Smartphone
  löschen und mit der BLE-PIN erneut koppeln.
- **Werksreset:** **BOOT zehn Sekunden** halten. WLAN- und NTRIP-Zugangsdaten,
  die alten Token und die BLE-Bonds werden gelöscht, der TCP-Streamtoken wird
  erneuert. Messpunkte, Projektarchive, importierte Absteckziele und
  Felddiagnose-Aufzeichnungen werden entfernt. Geräteidentität, WLAN-Passwort
  des Geräts, Gerätename, Hostname und Gerätecode bleiben erhalten.

Sicherungen enthalten WLAN- und NTRIP-Zugangsdaten im Klartext. Sie gehören
nicht in öffentliche Ablagen oder Support-Tickets.

## Verwandte Projekte

Diese Projekte befassen sich mit Vermessung, Empfängersteuerung und der
Übertragung von Korrekturdaten. ESP-RTK ist mit keinem davon verbunden.
Hardware und Lizenzen unterscheiden sich; NTRIP- oder NMEA-Unterstützung
allein macht die Firmware nicht austauschbar.

Stand der Quellenprüfung ist **02.11.2026**, verglichen mit dem hier
dokumentierten ESP-RTK V16.0.1. Die Angaben zu anderen Projekten stammen aus
deren Dokumentation und wurden hier nicht durch Gerätetests bestätigt.

| Projekt | Schwerpunkt und Unterschied zu ESP-RTK |
|---|---|
| [esp32-gps](https://github.com/mrichar1/esp32-gps) | Ebenfalls MicroPython, ESP32 und LC29H. NTRIP-Client, -Server und -Caster, BLE und ESP-NOW für Basisstationen und Relais; Bedienung über Konfiguration und Shell. |
| [SparkFun RTK Everywhere](https://github.com/sparkfun/SparkFun_RTK_Everywhere_Firmware) | Fertige RTK-Geräte mit Basis-/Roverbetrieb und mehreren Empfängerfamilien. Je nach Modell Ethernet, LTE, SD-Aufzeichnung oder Neigungskompensation; Vermessung häufig mit externer GIS-App. |
| [ESP32-XBee](https://github.com/nebkat/esp32-xbee) | Konfigurierbare UART/WLAN-Brücke mit Weboberfläche, NTRIP-Client/-Server/-Caster und TCP/UDP, etwa für den ArduSimple WiFi NTRIP Master. Ein Vermessungsablauf mit Projekten ist nicht dokumentiert. |
| [ESPrtk](https://esprtk.com/) | Kommerzielle 3.x-Firmware für den ursprünglichen ESP32, mit NTRIP-Caster, MQTT, LoRa, Bluetooth sowie optional Ethernet, Mobilfunk und SD-Aufzeichnung. Unser ESP32-S3/LC29H und unsere Projekt-/Absteckabläufe sind in den geprüften Unterlagen nicht belegt. ESPrtk-BT 4.x ist eine eigene Variante für Datenbrücken. |
| [RTKino](https://github.com/flyingsurveyor/RTKino) | Am ähnlichsten auf Geräteebene: ESP32-S3 mit Webvermessung, Qualitätsprüfung, Absteckung, GeoJSON/CSV und BLE. C++ mit ZED-F9P statt MicroPython mit LC29H; zusätzlich Basisbetrieb, UBX-Aufzeichnung und OLED-Bedienung. |
| [RTK-with-LC29H](https://github.com/krulkip/RTK-with-LC29H) | Arduino-Beispiele für ESP32/LC29H(EA), Bluetooth, zwei NTRIP-Caster und ESP-NOW. Eine integrierte Vermessungsoberfläche ist nicht dokumentiert; LoRa ist als weiterer Schritt geplant. |
| [lc29h](https://github.com/phryniszak/lc29h) | LC29H-Basis und -Rover über USB und kompatible Browser, mit WebRTC-Korrekturübertragung sowie NMEA-/GPX-Aufzeichnung. Benötigt keine ESP32-Firmware. |
| [GNSS RTK Planner](https://github.com/karolew/GNSS_RTK_Planner) | MicroPython-Prototyp auf ESP32/PX1122R mit Webplanung und Routenverfolgung; Schwerpunkt Navigation und Roversteuerung. |
| [RTKBase](https://github.com/Stefal/rtkbase) | Eigene Basisstation unter Linux, mit Weboberfläche, NTRIP/RTCM und RINEX-Konvertierung. Ergänzung für einen Rover auf Raspberry Pi oder ähnlicher Hardware. |
| [RilievoPY](https://github.com/flyingsurveyor/rilievopy) | Vermessungs-Webapp für Android/Termux und Raspberry Pi, mit Absteckung, Qualitätsprüfung, GIS/CAD-Exporten und PPK über RTKLIB. Für RTKino entwickelt; Anbindung an ESP-RTK nicht geprüft. |
| [LC29H GNSS Library](https://github.com/bnorth12/LC29H_GNSS-Library) | Arduino-Bibliothek für LC29H-Steuerung mit Basis-/Rover-/BLE-Beispielen. Technischer Baustein; eine vollständige Feldanwendung ist nicht dokumentiert. |
| [LC29HEA Rover Webpage](https://github.com/andreadebortoli01/RTK_ESP_LC29HEA_Rover_Webpage) | Kleines C++-Projekt mit LC29H(EA), NTRIP, Webkarte, NMEA-Aufzeichnung und IMU. Projektverwaltung und Absteckung sind nicht dokumentiert; keine Lizenzdatei gefunden. |

## Lizenz

ESP-RTK steht unter der GNU Affero General Public License, Version 3
(`AGPL-3.0-only`). Der Lizenztext steht in [LICENSE](LICENSE), Hinweise zu
eingebundenem Fremdcode in [THIRD_PARTY.md](THIRD_PARTY.md).
