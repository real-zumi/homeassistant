# Zabbix Sender für Home Assistant

Custom-Integration, die die Zustände ausgewählter Home-Assistant-Entitäten in
einem frei wählbaren Intervall an einen Zabbix-Server oder -Proxy schickt.
Der Versand nutzt das Zabbix-Sender-/Trapper-Protokoll (TCP, Standard-Port
10051, `ZBXD`-Header), genau wie das Kommandozeilen-Tool `zabbix_sender`.
Es wird keine zusätzliche Python-Bibliothek benötigt.

## Funktionen

- Ziel frei einstellbar: IP-Adresse oder DNS-Name, Port (Standard 10051)
- Hostname in Zabbix frei wählbar (der Host, an dem die Items hängen)
- Intervall in Sekunden frei wählbar (z. B. 30, 60, 300, minimal 5)
- Auswahl per Schalter/Mehrfachauswahl, welche Entitätstypen (Domains)
  gesendet werden, z. B. `sensor`, `binary_sensor`, `switch`, `climate` …
- Zusätzlich einzelne Entitäten ein- oder ausschließen
- `on/off`, `open/closed`, `home/not_home` usw. optional als `1/0`
  (damit Zabbix Graphen zeichnen kann)
- Optional Low-Level-Discovery: Zabbix legt die Items selbst an
- Diagnose-Sensoren: verarbeitete Werte, abgelehnte Werte, letzter Versand
- Dienst `zabbix_sender.send_now` für sofortigen Versand
- Alles nachträglich änderbar über **Konfigurieren**

Voraussetzung: Home Assistant 2025.2 oder neuer. Das Integrations-Icon
(Ordner `brand/`) wird ab Home Assistant 2026.3 angezeigt.

## Installation

**HACS (benutzerdefiniertes Repository):** Diesen Ordner als eigenes
GitHub-Repository anlegen, in HACS unter *Benutzerdefinierte Repositories*
mit Typ *Integration* hinzufügen, „Zabbix Sender“ installieren und Home
Assistant neu starten.

**Manuell:** Den Ordner `custom_components/zabbix_sender` nach
`/config/custom_components/zabbix_sender` kopieren und Home Assistant neu
starten.

Danach: *Einstellungen → Geräte & Dienste → Integration hinzufügen →
Zabbix Sender*.

## Einrichtung

Schritt 1, **Zabbix-Ziel**

| Feld | Beispiel | Bedeutung |
|---|---|---|
| Zabbix-Server / Proxy | `zabbix.example.lan` oder `192.168.1.10` | Empfänger der Werte |
| Trapper-Port | `10051` | Port des Zabbix-Trappers |
| Hostname in Zabbix | `homeassistant` | exakt der *Host name* des Hosts in Zabbix |
| Sendeintervall | `60` | Sekunden zwischen zwei Sendungen |

Schritt 2, **Was soll gesendet werden?**

| Feld | Standard | Bedeutung |
|---|---|---|
| Entitätstypen (Domains) | `sensor`, `binary_sensor` | alle Entitäten dieser Typen |
| Zusätzliche einzelne Entitäten | leer | werden zusätzlich gesendet |
| Ausgeschlossene Entitäten | leer | werden nie gesendet |
| Nur Entitäten mit diesen Labels | leer | nur Entitäten/Geräte mit z. B. Label `Zabbix` |
| Diagnose-/Konfigurations-Entitäten auslassen | an | ohne Batterie, Signalstärke, Firmware … |
| Versteckte und deaktivierte Entitäten auslassen | an | |
| Sensoren: nur Messwerte (State Class) | aus | nur Sensoren, die auch in der HA-Statistik sind |
| Nur geänderte Werte senden | aus | unveränderte Werte höchstens stündlich |
| Präfix für Item-Keys | `homeassistant` | ergibt Keys wie `homeassistant[sensor.x]` |
| on/off als 1/0 senden | an | wandelt Schaltzustände in Zahlen |
| Low-Level-Discovery senden | an | schickt die Entitätsliste für automatisches Anlegen |

Zustände `unavailable` und `unknown` werden nicht gesendet. Einzeln
hinzugefügte Entitäten werden immer gesendet, unabhängig von den Filtern.

**Tipp gegen zu viele Daten:** In Home Assistant ein Label `Zabbix` anlegen,
es an die gewünschten Entitäten oder Geräte hängen und in der Integration
unter „Nur Entitäten mit diesen Labels“ auswählen. Dann geht nur raus, was
du markiert hast. Die eigenen
Diagnose-Sensoren der Integration werden nur gesendet, wenn du sie unter
„Zusätzliche einzelne Entitäten“ auswählst.

## So kommen die Daten in Zabbix an

Jede Entität wird zu einem **Trapper-Item** mit dem Key

```
<präfix>[<entity_id>]
```

Beispiel mit Hostname `homeassistant` und Präfix `homeassistant`:

| Entität in Home Assistant | Zustand | Item-Key in Zabbix | gesendeter Wert |
|---|---|---|---|
| `sensor.temperatur_wohnzimmer` | `21.5` | `homeassistant[sensor.temperatur_wohnzimmer]` | `21.5` |
| `sensor.luftfeuchte_bad` | `63` | `homeassistant[sensor.luftfeuchte_bad]` | `63` |
| `binary_sensor.fenster_kueche` | `on` | `homeassistant[binary_sensor.fenster_kueche]` | `1` |
| `switch.poolpumpe` | `off` | `homeassistant[switch.poolpumpe]` | `0` |
| `sensor.wetter_zustand` | `sonnig` | `homeassistant[sensor.wetter_zustand]` | `sonnig` |

Das entspricht genau diesem Aufruf des Kommandozeilen-Tools, mit dem du
die Items auch von Hand testen kannst:

```bash
zabbix_sender -z zabbix.example.lan -p 10051 -s homeassistant \
  -k "homeassistant[sensor.temperatur_wohnzimmer]" -o 21.5
```

Technisch schickt die Integration pro Intervall ein Paket dieser Form
(nach dem `ZBXD`-Header):

```json
{
  "request": "sender data",
  "data": [
    {"host": "homeassistant", "key": "homeassistant[sensor.temperatur_wohnzimmer]", "value": "21.5", "clock": 1795449155},
    {"host": "homeassistant", "key": "homeassistant[binary_sensor.fenster_kueche]", "value": "1", "clock": 1795449155}
  ],
  "clock": 1795449155
}
```

Zabbix antwortet z. B. mit `processed: 2; failed: 0; total: 2`. Werte, für
die es in Zabbix (noch) kein passendes Item gibt, zählen als *failed* und
erscheinen im Sensor „Abgelehnte Werte“.

## Zabbix vorbereiten

### 1. Host anlegen

*Datenerfassung → Hosts → Host anlegen* (ältere Versionen:
*Konfiguration → Hosts*):

- **Host name:** `homeassistant` (genau wie in der Integration eingetragen)
- Gruppe nach Wahl, ein Interface ist für Trapper-Items nicht nötig.

### 2a. Items automatisch anlegen (Low-Level-Discovery, empfohlen)

**Schnellweg:** Die Vorlage
[`zabbix/zbx_template_homeassistant_zabbix_sender.yaml`](zabbix/zbx_template_homeassistant_zabbix_sender.yaml)
unter *Datenerfassung → Vorlagen → Importieren* einspielen (Exportformat
7.0, importierbar in Zabbix 7.x und 8.0) und mit dem Host `homeassistant`
verknüpfen. Danach am Host das Makro `{$HA.ALLOWED_HOSTS}` auf die IP von
Home Assistant setzen (leer = alles wird abgelehnt). Sie enthält genau die unten beschriebene Discovery-Regel samt
Item-Prototyp. Voraussetzung: Präfix in der Integration ist `homeassistant`.

Von Hand geht es so:

Die Integration schickt die Liste aller gesendeten Entitäten an den Key
`homeassistant.discovery` (einmal beim Start, bei Änderungen und
spätestens stündlich). Jede Zeile enthält diese Makros:

| Makro | Beispiel |
|---|---|
| `{#ENTITY_ID}` | `sensor.temperatur_wohnzimmer` |
| `{#DOMAIN}` | `sensor` |
| `{#NAME}` | `Temperatur Wohnzimmer` |
| `{#UNIT}` | `°C` |
| `{#TYPE}` | `numeric` oder `text` |

Am Host unter *Discovery rules → Create discovery rule*:

- **Name:** `Home Assistant Entitäten`
- **Type:** `Zabbix trapper`
- **Key:** `homeassistant.discovery`
- Reiter **Filters:** `{#TYPE}` *matches* `^numeric$`

Dann unter *Item prototypes → Create item prototype*:

- **Name:** `{#NAME}`
- **Type:** `Zabbix trapper`
- **Key:** `homeassistant[{#ENTITY_ID}]`
- **Type of information:** `Numeric (float)`
- **Units:** `{#UNIT}`

Nach dem ersten Discovery-Lauf legt Zabbix die Items an (ein bis zwei
Intervalle warten). Textwerte (`{#TYPE}` = `text`) werden durch den Filter
ausgelassen; wenn du sie brauchst, lege sie wie in 2b als Text-Item an
oder schließe sie in der Integration aus.

### 2b. Items von Hand anlegen

Am Host unter *Items → Create item*:

- **Name:** `Temperatur Wohnzimmer`
- **Type:** `Zabbix trapper`
- **Key:** `homeassistant[sensor.temperatur_wohnzimmer]`
- **Type of information:** `Numeric (float)` (bei Texten: `Text`)
- **Units:** `°C`
- **Allowed hosts** (optional): IP-Adresse von Home Assistant

### 3. Prüfen

- *Monitoring → Latest data*, Filter auf Host `homeassistant`
- In Home Assistant das Gerät „Zabbix homeassistant“ öffnen: „Verarbeitete
  Werte“ sollte steigen, „Abgelehnte Werte“ bei 0 liegen.

## Fehlersuche

- **„Keine Verbindung“ beim Einrichten:** Port 10051 auf Zabbix-Server/Proxy
  und Firewall prüfen.
- **Alle Werte abgelehnt:** Hostname stimmt nicht exakt mit dem *Host name*
  in Zabbix überein oder es gibt noch keine Items.
- **Verbindung wird sofort getrennt:** IP von Home Assistant steht nicht in
  *Allowed hosts* des Items, oder der Server verlangt PSK/TLS-Verschlüsselung
  (wird von dieser Integration nicht unterstützt).
- Details im Log mit:

```yaml
logger:
  logs:
    custom_components.zabbix_sender: debug
```

## Dateien

```
custom_components/zabbix_sender/
├── __init__.py        Setup, Dienst send_now
├── config_flow.py     Einrichtung und „Konfigurieren“
├── sender.py          Werte sammeln, Intervall, Discovery
├── zabbix.py          Zabbix-Sender-Protokoll (asyncio, ohne Abhängigkeiten)
├── sensor.py          Diagnose-Sensoren
├── const.py, manifest.json, services.yaml, strings.json
└── translations/      de, en
hacs.json
zabbix/zbx_template_homeassistant_zabbix_sender.yaml   Zabbix-Vorlage (LLD)
```
