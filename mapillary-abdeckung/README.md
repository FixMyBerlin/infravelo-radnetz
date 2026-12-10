# Mapillary-Abdeckung mit festem Stichtag

Ermittelt für jeden OSM-Weg des TILDA-Exports in `befahrungsbedarf/data/` (Berlin-Bounding-Box), ob es dort Mapillary-Fotos gibt: `pano` (360°-Panoramen), `regular` (normale Fotos) oder keine. Gezählt werden alle Fotos ab einem festen Stichtag. Nach der Leistungsbeschreibung dürfen Fotos nicht älter als aus 2024 sein, der Standard ist deshalb der **2024-01-01**.

[`befahrungsbedarf/build.py`](../befahrungsbedarf/README.md) liest das Ergebnis und entscheidet damit, welche Wege neu befahren werden müssen.

```bash
MAPILLARY_TOKEN=... python mapillary-abdeckung/build_coverage.py
# Vergleichslauf mit anderem Stichtag, in eine eigene Datei
MAPILLARY_TOKEN=... python mapillary-abdeckung/build_coverage.py --since 2024-06-01 --output /tmp/abdeckung.csv
```

Ein Lauf dauert etwa 5 Minuten. Er gehört zum [Turnus](../befahrungsbedarf/README.md#turnus-etwa-alle-2-monate), nach dem Laden des TILDA-Exports und vor `befahrungsbedarf/build.py`. Ohne `--output` überschreibt ein Vergleichslauf die Standarddatei; `befahrungsbedarf/build.py` warnt, wenn deren Stichtag nicht 2024-01-01 ist.

`MAPILLARY_TOKEN` ist ein Client-Token von [mapillary.com/dashboard/developers](https://www.mapillary.com/dashboard/developers) (Bitwarden). Das Token steht nie im Repo.

## Warum ein eigener Abgleich

TILDA hat das Attribut `mapillary_coverage` aus dem [Mapillary-Abgleich von vizsim](https://github.com/vizsim/mapillary_coverage). Der zählt nur die Fotos der letzten 30 Monate vor seinem Lauf, das Fenster wandert also jede Woche weiter. Fotos aus 2024 fallen dort nach und nach heraus, obwohl wir sie nutzen dürfen. Einen eingefrorenen Stand gibt es nicht.

Dieser Ordner rechnet dasselbe Verfahren mit festem Stichtag nach. Er übernimmt die Methode und die Werte von vizsim, nicht dessen Code. vizsim rechnet ganz Deutschland mit eigenen OSM-Auszügen. Hier reichen die Wege aus dem TILDA-Export, der ohnehin in `befahrungsbedarf/data/` liegt.

## Ablauf

1. **Gebiet**: die Berliner Bezirke und die Zusatzflächen (10-km-Ring) wie bei den Mapper-Masken, beschnitten auf die Ausdehnung des TILDA-Exports. Das Kartierungsnetz liegt ganz darin.
2. **Kacheln**: die Mapillary-Coverage-Tiles (`mly1_computed_public`, Zoom 14, Layer `sequence`), die das Gebiet berühren, etwa 950 Stück. Jede Sequenz hat ein Aufnahmedatum (`captured_at`) und die Kennung `is_pano`. Die Kacheln liegen danach in `data/tiles/` und werden nach 7 Tagen neu geladen.
3. **Filter**: Sequenzen ab dem Stichtag, getrennt nach Panorama und normal, mit 10 m Puffer.
4. **Abdeckung je Weg**: der Längenanteil jedes OSM-Wegs in den Puffern. Ab 60 % gilt der Weg als abgedeckt. Liegt er über beiden Schwellen, gewinnt `pano`.

Gemessen wird an der Mittellinie des OSM-Wegs (`roads`, `roadsPathClasses` und `bikelanes` ohne `prefix`). Radwege, die TILDA aus der Straßen-Mittellinie ableitet, haben dieselbe `osm_id` und übernehmen deren Wert, wie in TILDA.

## Eingangsdaten

| Datei | Inhalt |
|---|---|
| `../befahrungsbedarf/data/roads.fgb`, `roadsPathClasses.fgb`, `bikelanes.fgb` | TILDA-Export, `data/download_tilda.sh befahrungsbedarf` |
| `../data/Berlin Bezirke.gpkg`, `../data/Berlin Bezirke Zusatzflächen.gpkg` | Gebiet |
| `data/tiles/` | zwischengespeicherte Kacheln (nicht versioniert) |

## Ausgabe (`output/`, nicht versioniert)

| Datei | Inhalt |
|---|---|
| `mapillary_abdeckung.csv` | nur abgedeckte Wege: `osm_id`, `mapillary_coverage` (`pano`/`regular`), `anteil_pano`, `anteil_regular` (Längenanteil 0–1) |
| `mapillary_abdeckung.json` | Stichtag (`fotos_ab`), jüngstes Foto, Zeitpunkt des Laufs, TILDA-Export, Kennzahlen |

## Prüfung gegen vizsim

Mit dem Stichtag von vizsim (`--since 2024-05-30`, gegen dessen Lauf vom 2026-11-30) stimmt das Ergebnis auf 99,5 % der Weglänge mit `mapillary_coverage` in TILDA überein. Die Abweichungen kommen von Fotos, die nach dem 30.11. hochgeladen wurden. Das Verfahren ist also gleichwertig.

## Grenzen

- Das Aufnahmedatum gilt je Sequenz, nicht je Foto. Wie bei vizsim.
- Ein Weg ohne Treffer steht nicht in der CSV und gilt als nicht abgedeckt.
- Die Kacheln zeigen nur öffentliche Mapillary-Bilder.

## Tests

```bash
.venv/bin/python -m unittest mapillary-abdeckung/test_build_coverage.py
```
