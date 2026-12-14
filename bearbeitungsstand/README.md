# Bearbeitungsstand

`load_status.py` liest, welche Linien im Mapping-Editor ([radnetz-mapping.netlify.app](https://radnetz-mapping.netlify.app/)) als erledigt markiert sind. Es hat kein eigenes Ergebnis, sondern wird von zwei Skripten aufgerufen, bevor sie ihre Daten schreiben.

Der Editor speichert die Markierung „Done“ je Linie in der [key-value-db](https://github.com/FixMyBerlin/key-value-db), nicht in OSM. Jede Aufgabe hat dort ein eigenes Projekt. Ein Eintrag bedeutet erledigt; nimmt jemand die Markierung zurück, ist der Eintrag weg. Es gibt nur diese zwei Zustände.

| Aufgabe | Projekt in der key-value-db | id des Eintrags | Skript |
|---|---|---|---|
| Kartierung des Netzes | `infravelo-tracker` | `lfd_nr` der Netzkante | `mapping-zuteilung/assign_accounts.py` |
| Radwege an der Mittellinie (`track`) | `infravelo-track-tracker` | `id` des Wegs, z. B. `way/123/cycleway/right` | `ren-kartierung-tracks/build_kartierung_tracks.py` |

## Attribute

Beide Skripte ergänzen je Linie:

| Attribut | Inhalt |
|---|---|
| `bearbeitungsstand` | `erledigt` oder `offen` |
| `erledigt_von` | OSM-Name der Person, die markiert hat |
| `erledigt_am` | Datum der Markierung |

Die Gebiete der Zuteilung bekommen zusätzlich `km_erledigt` und `erledigt_prozent`.

## Cache

Jeder Abruf wird mit Zeitpunkt in `cache/<aufgabe>.json` abgelegt (nicht versioniert). Ist die API nicht erreichbar, verwendet das Skript diesen Stand und meldet das im Log. Das Lesen braucht keinen Login; die API verlangt nur den `Origin` des Editors, den das Skript mitschickt.

## Stand in TILDA aktualisieren

Ein Befehl, der auch unbeaufsichtigt laufen darf (Henris Automation am Morgen):

```bash
bearbeitungsstand/4_publish_bearbeitungsstand.sh              # Ziel: production
bearbeitungsstand/4_publish_bearbeitungsstand.sh --env staging
bearbeitungsstand/4_publish_bearbeitungsstand.sh --ohne-upload  # bis zum Push, ohne Upload
```

Er baut nichts. Er nimmt die drei Datensätze, wie sie in `tilda-static-data` eingecheckt sind (`infravelo-ren-netz-zuteilung-netz`, `infravelo-ren-netz-zuteilung-gebiete`, `infravelo-ren-kartierung-tracks`), und schreibt nur den Bearbeitungsstand aus der key-value-db hinein (`apply_status.py`):

1. `infravelo-radnetz` und `tilda-static-data` auf `origin/main` bringen (`git fetch`, `git merge --ff-only`). Abbruch, wenn ein Repo nicht auf `main` ist, sich nicht vorspulen lässt oder `tilda-static-data` eigene, nicht gepushte Commits hat (die würden sonst mit gepusht).
2. `bearbeitungsstand`, `erledigt_von`, `erledigt_am` je Kante bzw. Weg und `km_erledigt`, `erledigt_prozent` je Gebiet neu setzen, dazu den Zeitpunkt des Abrufs in `description` und `dataUpdatedNote` der `meta.ts`. Netz, Kanten, `lfd_nr` und Geometrie bleiben, wie sie sind. Eine geteilte Kante gilt als erledigt, wenn ihr Vorgänger es ist (`vorgaenger_lfd_nr` in `mapping-zuteilung/assignment.csv`, nur gelesen).
3. Nur diese drei Ordner committen und pushen. Andere Änderungen in `tilda-static-data` bleiben unberührt und gehen nicht mit. Abbruch vorher, wenn in diesen Ordnern schon etwas offen ist.
4. Hochladen nach TILDA. Abbruch vorher, wenn `tilda-geo` nicht aus diesem `tilda-static-data` hochlädt (`bun run static-datasets-link`).

Bei einem Abbruch steht der Grund in der letzten Zeile, der Exit-Code ist 1, und das Skript hat nichts committet oder gepusht. Ändert sich der Stand nicht, gibt es keinen Commit.

Warum im eigenen Checkout und nicht in einem `git worktree`: `tilda-geo` lädt über einen Symlink aus genau diesem Checkout hoch. Ein Commit mit Pfadangabe (`git commit -- <Ordner>`) nimmt nur diese Ordner mit, auch wenn sonst etwas vorgemerkt ist.

**Neues Netz** (nur von Hand, nach `./build_mapper_outputs.sh` bzw. einem neuen Netz): `--neu-bauen` baut vorher Zuteilung und Tracks in diesem Repo (`update_assignment.py`, `build_kartierung_tracks.py`) und kopiert die Ausgaben nach `tilda-static-data`. Nimmt die Zuteilung neue Kanten auf, bricht der Befehl davor ab: erst `mapping-zuteilung/assignment.csv` committen und pushen, dann erneut starten. Sonst könnte ein Lauf anderswo dieselben Nummern anders vergeben. Erst danach sieht der tägliche Lauf das neue Netz.

Voraussetzungen: `tilda-static-data` und `tilda-geo` liegen als Geschwister-Ordner neben diesem Repo (sonst `TILDA_STATIC_DATA_DIR` und `TILDA_GEO_DIR` setzen); in `tilda-geo` ist die `.env` mit S3-Zugang und dem Atlas-Key des Ziels eingerichtet (siehe `app/scripts/StaticDatasets/README.md`).

Meldet das Log erledigte Linien, die nicht mehr im Datensatz stehen, hat sich deren id geändert oder die Linie ist entfallen.
