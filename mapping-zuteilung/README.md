# Mapping-Zuteilung

Teilt das Kartierungsnetz auf die Mapping-Accounts auf: Pro Bezirk bekommt jeder Account ein zusammenhängendes Gebiet mit ähnlich vielen Netz-Kilometern, damit alle gleichzeitig arbeiten können.

**Die Zuteilung steht in zwei eingecheckten Tabellen** (siehe unten). Gebiete, Accounts und die Nummern der Kanten (`lfd_nr`) ändern sich nicht mehr: An `lfd_nr` hängen die Markierungen „erledigt“ der Mapper im Editor (key-value-db, Projekt `infravelo-tracker`). Regelmäßig läuft nur noch das Update.

| Phase | Skript | Wann |
|---|---|---|
| Ersterfassung | `assign_accounts.py` | einmalig; bricht ab, solange `assignment.csv` existiert |
| **Update** | `update_assignment.py` | nur von Hand, auf Anweisung, nach einem neuen Netz (`./build_mapper_outputs.sh`, nach TILDA mit `bearbeitungsstand/4_publish_bearbeitungsstand.sh --neu-bauen`) |
| Bearbeitungsstand | `bearbeitungsstand/4_publish_bearbeitungsstand.sh` | täglich, auch unbeaufsichtigt; ändert nur den Stand „erledigt“ im eingecheckten Datensatz, nie `assignment.csv` |

Gemeinsam genutzt: `assignment_output.py` (Tabellen der Zuteilung, Bearbeitungsstand, Statistik, Editor-Links, Ausgabe).

## Update (regelmäßig)

```bash
.venv/bin/python mapping-zuteilung/update_assignment.py            # schreibt output/ und ergänzt assignment.csv
.venv/bin/python mapping-zuteilung/update_assignment.py --dry-run  # nur output/, assignment.csv bleibt
```

1. **Kanten zuordnen.** Jede Kante des aktuellen Kartierungsnetzes bekommt über ihre `element_nr` die `lfd_nr`, den Account und den Planungsraum aus `assignment.csv`. Was so nicht passt, wird mit den Zeilen ohne `element_nr` verglichen: Anfangs- und Endpunkt liegen höchstens 3 m auseinander, in beliebiger Richtung. Hat ein neuer Stand des Radverkehrsnetzes die `element_nr` umbenannt oder die Kante geteilt (`netzstaende/kanten.csv`), behält der Nachfolger die `lfd_nr` (bei Teilung das längste Stück; die anderen Stücke bekommen eine neue `lfd_nr` mit `vorgaenger_lfd_nr`).
2. **Neue Kanten einflechten.** Eine Kante ohne Gegenstück bekommt den Account ihres Planungsraums aus `assignment_plr.csv` und eine neue `lfd_nr` hinter der höchsten. Sie wird in `assignment.csv` aufgenommen (`aufgenommen` = Datum des Laufs). **Danach `assignment.csv` committen**, sonst vergibt der nächste Lauf die Nummer an einer anderen Stelle neu.
3. **Umland.** Eine Kante, deren Mittelpunkt außerhalb Berlins liegt, gehört zum Gebiet „Umland (außerhalb Berlins)“: Ihr Planungsraum ist die Zusatzfläche ihres Bezirks aus `data/Berlin Bezirke Zusatzflächen.gpkg` (`plr_id` `umland_<Bezirksnummer>`), der Account steht wie bei den PLR in `assignment_plr.csv`. Das gilt auch für Kanten, die `assignment.csv` noch einem PLR in Berlin zuordnet; die `lfd_nr` bleibt. Ein Mapper kümmert sich so um die langen Wege außerhalb, statt dass sie an mehrere Gebiete gehen.
4. **Entfallene Kanten.** Zeilen von `assignment.csv`, deren Kante nicht mehr im Netz ist, fehlen in der Ausgabe; ihre Nummer wird nicht wieder vergeben. Hatten sie eine Markierung, meldet das Log das.
5. **Bearbeitungsstand** aus dem Editor übertragen, siehe [`bearbeitungsstand/`](../bearbeitungsstand/README.md).

Die `lfd_nr` der Zuteilung ist damit eine eigene Nummer. Sie ist anfangs gleich der `lfd_nr` des REN+-Netzes vom 2026-10-26, weicht aber ab, sobald `ren-network/merge_networks.py` das Netz neu nummeriert (dort ist `lfd_nr` nur eine laufende Nummer nach `element_nr`).

## Unbeaufsichtigter Lauf

Der tägliche Lauf (`bearbeitungsstand/4_publish_bearbeitungsstand.sh`, siehe [`bearbeitungsstand/`](../bearbeitungsstand/README.md#stand-in-tilda-aktualisieren)) ruft `update_assignment.py` nicht auf. Er nimmt den eingecheckten Datensatz in `tilda-static-data` und setzt dort nur den Bearbeitungsstand neu. Er kann also keine neuen Kanten finden, keine `lfd_nr` vergeben und `assignment.csv` nicht ändern, und er hängt nicht vom lokal gebauten Netz (`ren-network/output/`) des Rechners ab, auf dem er läuft. Neue Kanten kommen nur von Hand in die Zuteilung: `update_assignment.py` (über `./build_mapper_outputs.sh`), `assignment.csv` committen und pushen, dann `4_publish_bearbeitungsstand.sh --neu-bauen`.

## Zuteilung (eingecheckt)

| Datei | Inhalt |
|---|---|
| `assignment.csv` | je Kante `lfd_nr`, `element_nr`, `account`, `plr_id`, `aufgenommen`; für Kanten ohne `element_nr` zusätzlich Anfangs- und Endpunkt (`anfang_x` … `ende_y`, EPSG:25833) |
| `assignment_plr.csv` | je LOR-Planungsraum der `account`; die Gebiete sind die PLR eines Accounts in einem Bezirk |

Bezirk, Name des Planungsraums und `reihenfolge` einer Kante ergeben sich aus ihrer `plr_id` und den LOR-Daten, die Gebiete aus `assignment_plr.csv`.

Angelegt aus den Datensätzen „Zuteilung Netz“ und „Zuteilung Gebiete“ auf tilda-geo.de (Upload vom 2026-10-26, 5 Accounts, 12.062 Kanten, 60 Gebiete). Das ist der Stand, auf den die Mapper ihre Markierungen gesetzt haben.

## Ersterfassung (abgeschlossen)

`assign_accounts.py` hat die Gebiete geschnitten: Jede Kante gehört über ihren Mittelpunkt zu einem LOR-Planungsraum (PLR). Pro Bezirk wachsen von weit auseinander liegenden Startpunkten Gebiete über benachbarte PLR; danach wechseln PLR an den Gebietsgrenzen, solange das die Kilometer ausgleicht. Die Bezirke sind ab Neukölln gegen den Uhrzeigersinn nummeriert (`reihenfolge`). Gleiche Eingangsdaten und gleiche `accounts.txt` ergeben dieselbe Zuteilung. Optionen: `--start-district`, `--simplify`, `--reassign` (überschreibt `assignment.csv` und `assignment_plr.csv`; verschiebt Gebiete und Nummern).

## Eingangsdaten

| Datei | Inhalt |
|---|---|
| `assignment.csv`, `assignment_plr.csv` | Zuteilung, siehe oben |
| `../ren-network/output/ren_netz_korrigiert.gpkg` | REN+-Netz mit den Lagekorrekturen (Layer `ren_netz`, Schritt 3 `netzanpassungen/apply_app_result.py`), auf dem die Mapper arbeiten; verteilt wird nur das Kartierungs-Netz (`bearbeitet_2025` nicht `ja`) |
| `data/lor_plr_2021.geojson` | [LOR-Planungsräume 2021](https://gdi.berlin.de/services/wfs/lor_2021), Layer `a_lor_plr_2021`; im Update für Bezirk, Planungsraum neuer Kanten und Gebiete |
| `accounts.txt` | Ein Account pro Zeile; nur für die Ersterfassung |

`data/lor_plr_2021.geojson` kommt aus dem gemeinsamen Drive-Ordner (`data/download_inputs.py`) und ist nicht versioniert.

## Ausgabe

In `output/` (nicht versioniert):

| Datei | Inhalt |
|---|---|
| `zuteilung_netz.geojson` | Netzkanten mit `netz_quellen`, `routen_fernradweg`, `nur_radfernweg`, `lfd_nr`, `reihenfolge`, `bezirk`, `abgabe`, `plr_id`, `plr_name`, `account`, `bearbeitungsstand`, `erledigt_von`, `erledigt_am`, `editor_markdown` |
| `zuteilung_gebiete.geojson` | Ein Gebiet je Bezirk und Account mit `abgabe` und der Statistik als Attribute, `km_erledigt`, `erledigt_prozent` und `editor_markdown` |
| `zuteilung_statistik.csv` | Je Bezirk und Account: Kilometer, Kanten, PLR, Kilometer je Netzklasse und an Hauptverkehrsstraßen, erledigte Kilometer, Abweichung vom Bezirksmittel |

`abgabe` ist die Abgabe des Gebiets aus `data/Berlin Bezirke.gpkg` (`processing/helpers/bezirke.py`), z. B. „Abgabe 2: Süd und West“; eine Kante hat die Abgabe ihres Gebiets. Eine Kante des Radvorrangnetzes gehört zusätzlich zu Abgabe 1 und hat beide, getrennt durch `;` (`Abgabe 1: Radvorrangnetz; Abgabe 2: Süd und West`, `abgabe_der_netzkante`). Der Kartenfilter in TILDA zerlegt den Wert (`kind: 'list'`): Abgabe 1 und 2 zusammen zeigen das Radvorrangnetz und Abgabe 2. Die Gebiete haben nur ihre Abgabe.

`nur_radfernweg` ist „ja“, wenn die Kante auf einem Radfernweg liegt und in keinem Netz des Senats (Radverkehrsnetz, Hauptstraßennetz, Radschnellverbindungen), auch nicht teilweise: aus dem Detailnetz übernommen oder in der App gezeichnet (Stand 14.12.: 169 Kanten, 72,5 km). Für diese Wege gelten bei Mapillary andere Altersgrenzen. Das Gebiet „Umland (außerhalb Berlins)“ gehört als Ganzes zu Abgabe 2 (`UMLAND_ABGABE_NR` in `assignment_output.py`), auch die Umland-Kanten von Pankow, Marzahn-Hellersdorf und Reinickendorf. Die Kartierung (`netzanpassungen`) und die Validierung ordnen eine Kante dagegen nach ihrer `bezirksnummer` zu: Diese Umland-Kanten (Stand 13.12.: 9 Kanten, 16,8 km) sind dort in Abgabe 3. Der Filter zeigt in beiden Ebenen also fast, aber nicht genau dieselben Kanten. Für Ausgaben von vor diesem Feld ergänzt `add_abgabe.py` es, ohne die Zuteilung neu zu berechnen.

`editor_markdown` ist ein Link in den Mapping-Editor (`EDITOR_URL` in `assignment_output.py`). Er öffnet die Karte an der Kante bzw. im Gebiet und zeigt die Maske des Kartierungsnetzes und die Zuteilung, gefiltert auf den Account des Features.
