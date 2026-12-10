# Mapillary-Abdeckung mit festem Stichtag

Der Ordner hält den **Mapillary-Fotostand**: alle Mapillary-Sequenzen in Berlin und im Ring um Berlin ab einem festen Stichtag. Nach der Leistungsbeschreibung dürfen Fotos nicht älter als aus 2024 sein, der Stichtag ist deshalb der **2024-01-01**.

[`befahrungsbedarf/build.py`](../befahrungsbedarf/README.md) rechnet bei jedem Lauf aus dem Fotostand, ob es für einen Weg Fotos gibt: `pano` (360°-Panoramen), `regular` (normale Fotos) oder keine. Damit entscheidet es, welche Wege neu befahren werden müssen.

| Datei | Aufgabe |
|---|---|
| `download_sequences.py` | lädt die Sequenzen und schreibt den Fotostand, etwa alle 2 Monate |
| `coverage.py` | Abdeckung je Weg aus dem Fotostand, von `befahrungsbedarf/build.py` bei jedem Lauf genutzt |

## Fotostand erneuern

Etwa alle 2 Monate, damit neue Fotos zählen. Der Fotostand liegt im gemeinsamen Google Drive, damit alle mit denselben Fotos rechnen.

1. Laden (etwa 5 Minuten, braucht den TILDA-Export der Prozessierung für die Ausdehnung):
   ```bash
   MAPILLARY_TOKEN=... .venv/bin/python mapillary-abdeckung/download_sequences.py
   ```
   Das schreibt `data/mapillary_sequenzen_<heute>.fgb` und `.json`.
2. In `data/download_inputs.py` `MAPILLARY_STAND` auf `<heute>` setzen und die beiden Dateinamen in `mapillary-abdeckung/.gitignore` anpassen.
3. Ins Drive legen: `.venv/bin/python data/download_inputs.py --stage <ordner>`, die beiden Dateien aus `<ordner>` in den Drive-Ordner hochladen (der alte Stand kann dort bleiben).
4. `.venv/bin/python data/download_inputs.py --write-manifest`, dann `data/download_inputs.py`, `data/inputs.json` und `.gitignore` committen. Erst pushen, wenn die Dateien im Drive liegen, sonst bricht bei den anderen `data/download_inputs.py` ab.

Die anderen bekommen den neuen Stand mit `.venv/bin/python data/download_inputs.py` (läuft auch zu Beginn von `1_build_ren_netz.sh`). Ein neuer Stand ist eine neue Datei mit neuem Namen, deshalb ersetzt die Drive-Abfrage nie einen frisch geladenen Stand.

`MAPILLARY_TOKEN` ist ein Client-Token von [mapillary.com/dashboard/developers](https://www.mapillary.com/dashboard/developers) (Bitwarden). Das Token steht nie im Repo und nie in einer Fehlermeldung.

## Warum ein eigener Abgleich

TILDA hat das Attribut `mapillary_coverage` aus dem [Mapillary-Abgleich von vizsim](https://github.com/vizsim/mapillary_coverage). Der zählt nur die Fotos der letzten 30 Monate vor seinem Lauf, das Fenster wandert also jede Woche weiter. Fotos aus 2024 fallen dort nach und nach heraus, obwohl wir sie nutzen dürfen. Einen eingefrorenen Stand gibt es nicht.

Dieser Ordner rechnet dasselbe Verfahren mit festem Stichtag nach. Er übernimmt die Methode und die Werte von vizsim, nicht dessen Code.

Der Fotostand speichert Sequenzen, keine Abdeckung je Weg: Die Fotos ändern sich nur alle paar Wochen, die Wege mit jedem TILDA-Export. So bekommt auch ein neu gezeichneter Weg mit neuer OSM-ID seine Fotos.

## Ablauf

`download_sequences.py`:

1. **Gebiet**: die Berliner Bezirke und die Zusatzflächen (10-km-Ring) wie bei den Mapper-Masken, beschnitten auf die Ausdehnung des TILDA-Exports der Prozessierung. Das Kartierungsnetz liegt ganz darin.
2. **Kacheln**: die Mapillary-Coverage-Tiles (`mly1_computed_public`, Zoom 14, Layer `sequence`), die das Gebiet berühren, etwa 920 Stück. Jede Sequenz hat ein Aufnahmedatum (`captured_at`) und die Kennung `is_pano`. Die Kacheln liegen danach in `data/tiles/` und werden nach 7 Tagen neu geladen.
3. **Filter**: Sequenzen ab dem Stichtag (`--since`, Standard 2024-01-01). Eine Sequenz, die über mehrere Kacheln läuft, steht als ein Stück je Kachel in der Datei.

`coverage.py`, je Weg:

4. **Puffer**: 10 m um die Sequenzen, getrennt nach Panorama und normal.
5. **Abdeckung**: der Längenanteil des Wegs in den Puffern. Ab 60 % gilt der Weg als abgedeckt. Liegt er über beiden Schwellen, gewinnt `pano`.

Gemessen wird an der Geometrie des TILDA-Wegs. Bei Radwegen, die TILDA aus der Straßen-Mittellinie ableitet, ist das die Mittellinie, wie bei vizsim.

## Dateien

| Datei | Inhalt |
|---|---|
| `../processing/data-raw-tilda/*.fgb` | TILDA-Export der Prozessierung, nur für die Ausdehnung des Gebiets |
| `../data/Berlin Bezirke.gpkg`, `../data/Berlin Bezirke Zusatzflächen.gpkg` | Gebiet |
| `data/tiles/` | zwischengespeicherte Kacheln (nicht versioniert) |
| `data/mapillary_sequenzen_<stand>.fgb` | Fotostand: Linien mit `captured_at` (UTC) und `is_pano`, etwa 27 MB; im Drive, nicht versioniert |
| `data/mapillary_sequenzen_<stand>.json` | Stand, Stichtag (`fotos_ab`), jüngstes Foto, Kacheln, Zahl der Stücke; im Drive, nicht versioniert |

## Prüfung gegen vizsim

Mit dem Stichtag von vizsim (2024-05-30, gegen dessen Lauf vom 2026-11-30) stimmt das Ergebnis auf 99,5 % der Weglänge mit `mapillary_coverage` in TILDA überein. Die Abweichungen kommen von Fotos, die nach dem 30.11. hochgeladen wurden. Das Verfahren ist also gleichwertig.

## Grenzen

- Das Aufnahmedatum gilt je Sequenz, nicht je Foto. Wie bei vizsim.
- Die Kacheln zeigen nur öffentliche Mapillary-Bilder.
- Fotos, die nach dem Fotostand hochgeladen wurden, zählen erst mit dem nächsten Fotostand.

## Tests

```bash
.venv/bin/python -m unittest mapillary-abdeckung/test_coverage.py
```
