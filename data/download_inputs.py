#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
download_inputs.py
--------------------------------------------------------------------
Lädt die statischen Eingangsdaten, die nicht im Repo liegen, aus dem gemeinsamen S3-Bucket (s3_store.py, Ordner
statisch/) und legt sie an ihre Stelle im Repo. So rechnen alle mit denselben Dateien.

data/inputs.json (eingecheckt) hält je Datei Größe, Prüfsumme und S3-Version fest. Geladen werden nur Dateien, die
lokal fehlen oder davon abweichen; stimmen alle, braucht das Skript weder Netz noch Zugang. Weicht eine
heruntergeladene Datei ab, bricht es ab, bevor es etwas überschreibt. Weil die Version feststeht, bekommt auch ein
älterer Commit seine Dateien.

Aufruf (im Projekt-Root):
    .venv/bin/python data/download_inputs.py                    # herunterladen und prüfen (ohne Mapillary-Fotostand)
    .venv/bin/python data/download_inputs.py --mapillary        # nur den Mapillary-Fotostand
    .venv/bin/python data/download_inputs.py --upload <pfad>…   # neue Dateien hochladen, inputs.json schreiben

Wird außerdem zu Beginn von ren-network/merge_networks.py und
netzanpassungen/write_app_input.py aufgerufen.
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import s3_store  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
MANIFEST_PATH = ROOT / 'data' / 'inputs.json'
S3_PREFIX = 'statisch'

# Stände des Radverkehrsnetzes (Geoportal, Layer radverkehrsnetz:radverkehrsnetz), benannt nach dem Tag des Abrufs.
# Jeder Stand ist eine eigene Datei, keine wird ersetzt (netzstaende/README.md). Die Pipeline rechnet mit
# RADVERKEHRSNETZ_STAND; ältere Stände braucht der Abgleich alter mit neuen Kanten.
RADVERKEHRSNETZ_STAENDE = ('2026-09-29', '2026-12-08')
RADVERKEHRSNETZ_STAND = '2026-12-08'



def radverkehrsnetz_path(stand: str = RADVERKEHRSNETZ_STAND) -> Path:
    if stand not in RADVERKEHRSNETZ_STAENDE:
        raise SystemExit(f"Unbekannter Stand des Radverkehrsnetzes: {stand} (bekannt: {', '.join(RADVERKEHRSNETZ_STAENDE)})")
    return ROOT / 'data' / 'netzquellen' / f'radverkehrsnetz_{stand}.gpkg'


# Mapillary-Fotostand: eine Datei, die jeder neue Stand ersetzt (mapillary-abdeckung/download_sequences.py lädt ihn
# gleich hoch). Nur der Befahrungsbedarf braucht sie: download() ohne Namen (Netz-Pipeline) lässt sie aus,
# mapillary-abdeckung/mapillary_coverage.py lädt sie mit download(MAPILLARY_FILES).
MAPILLARY_FILES = ('mapillary-abdeckung/data/mapillary_sequenzen.fgb',)


def mapillary_path() -> Path:
    return ROOT / MAPILLARY_FILES[0]


# Eingangsdaten, die weder im Repo liegen noch von einem Skript geladen werden (Pfad im Repo, im Bucket derselbe Pfad
# unter statisch/)
INPUT_FILES = (
    'data/netzquellen/hauptstrassennetz.gpkg',
    *(f'data/netzquellen/radverkehrsnetz_{stand}.gpkg' for stand in RADVERKEHRSNETZ_STAENDE),
    'data/netzquellen/radschnellverbindungen.gpkg',
    'data/netzquellen/touristisches_radnetz.gpkg',
    'data/netzquellen/knotenpunkte_2025.geojson',
    'data/Berlin Straßenabschnitte Detailnetz 2026-10-06.fgb',
    'data/Berlin Straßenabschnitte Detailnetz 2025-11-17.fgb',
    'data/Berlin Verbindungspunkte Detailnetz.fgb',
    'mapping-zuteilung/data/lor_plr_2021.geojson',
    'gruenanlagen/output/gruenanlagen.gpkg',
    *MAPILLARY_FILES,
)

logging.basicConfig(stream=sys.stdout, level=logging.INFO,
                    format='%(asctime)s - %(levelname)s - %(message)s')


def read_manifest() -> dict:
    return json.loads(MANIFEST_PATH.read_text(encoding='utf-8')) if MANIFEST_PATH.exists() else {}


def upload(names, store=None):
    """Lädt die lokalen Dateien names nach S3 und trägt sie in inputs.json ein; die übrigen Einträge bleiben."""
    names = list(names)
    unknown = [name for name in names if name not in INPUT_FILES]
    if unknown:
        raise SystemExit(f"Nicht in INPUT_FILES (data/download_inputs.py): {unknown}")
    missing = [name for name in names if not (ROOT / name).exists()]
    if missing:
        raise SystemExit(f"Fehlen lokal: {missing}")
    manifest = read_manifest()
    changed = [name for name in names if not (manifest.get(name, {}).get('version_id')
                                              and s3_store.same_content(ROOT / name, manifest[name]))]
    if not changed:
        logging.info('Nichts hochzuladen: alle Dateien sind wie in data/inputs.json')
        return
    store = store or s3_store.open_store()
    for name in changed:
        info = store.upload(ROOT / name, s3_store.object_key(S3_PREFIX, name))
        manifest[name] = {key: info[key] for key in ('size', 'sha256', 'version_id')}
        # Nach jeder Datei schreiben: Bricht die nächste ab, ist diese schon eingetragen
        ordered = {known: manifest[known] for known in INPUT_FILES if known in manifest}
        MANIFEST_PATH.write_text(json.dumps(ordered, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        logging.info(f"Hochgeladen: {name} ({info['size'] / 1e6:.1f} MB)")
    logging.info('data/inputs.json committen, dann bekommen die anderen die neuen Dateien')


def download(names=None, store=None):
    """Lädt die Eingangsdaten names (Standard: alle außer dem Mapillary-Fotostand)."""
    names = list(names or [name for name in INPUT_FILES if name not in MAPILLARY_FILES])
    manifest = read_manifest()
    unlisted = [name for name in names if name not in manifest]
    if unlisted:
        raise SystemExit(f"Fehlen in data/inputs.json: {unlisted}. Mit --upload hochladen.")
    # Nur laden, was lokal fehlt oder von inputs.json abweicht
    outdated = [name for name in names if not s3_store.same_content(ROOT / name, manifest[name])]
    if not outdated:
        logging.info(f"{len(names)} Eingangsdaten lokal vorhanden und wie in data/inputs.json")
        return
    store = store or s3_store.open_store()
    store.fetch({ROOT / name: {**manifest[name], 'key': s3_store.object_key(S3_PREFIX, name)} for name in outdated})
    logging.info(f"{len(outdated)} von {len(names)} Eingangsdaten aus S3 geladen und geprüft: {outdated}")


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0],
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--upload', nargs='+', metavar='PFAD', help='diese Dateien (Pfad im Repo) nach S3 hochladen')
    parser.add_argument('--mapillary', action='store_true', help='nur den Mapillary-Fotostand laden')
    args = parser.parse_args()
    if args.upload:
        upload([os.path.relpath(Path(name).absolute(), ROOT) for name in args.upload])
    elif args.mapillary:
        download(MAPILLARY_FILES)
    else:
        download()


if __name__ == '__main__':
    main()
