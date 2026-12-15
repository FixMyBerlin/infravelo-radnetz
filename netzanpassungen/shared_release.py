#!/usr/bin/env python3
"""
shared_release.py
--------------------------------------------------------------------
The released state everybody works with, in the shared S3 bucket (data/s3_store.py), per area (Gebiet):

    generiert/<gebiet>/manifest.json                      the one accepted list: file → S3 version and checksum, when, by
                                                          whom, from which commits, what was open
    generiert/<gebiet>/netzanpassungen_<gebiet>.json      input file of the Netzanpassungen app
    generiert/<gebiet>/knotenpunkte_bewerten.geojson      node file of the Knotenpunkt app (area berlin only)
    generiert/<gebiet>/korrekturen_konflikte.csv          conflict list of step 3, to compare the next build with

Only the release gate (compare_app_input.py --freigeben) writes it, at the end of a build. It uploads the files first
and replaces the manifest last, and only if nobody else released since the gate compared. Builds that are not
released stay on the own machine.

netzanpassungen/output/released/ is the local copy of that state. The apps import their files from there.

    .venv/bin/python netzanpassungen/shared_release.py [--gebiet berlin]   # fetch the released state
"""

import argparse
import json
import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "data"))
import s3_store  # noqa: E402

RELEASED_DIR = Path(__file__).resolve().parent / "output" / "released"
MANIFEST_NAME = "manifest.json"


def prefix(gebiet):
    return f"generiert/{gebiet}"


def manifest_key(gebiet):
    return s3_store.object_key(prefix(gebiet), MANIFEST_NAME)


def write_local_manifest(manifest, folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / MANIFEST_NAME).write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")


def fetch(gebiet, store, folder=RELEASED_DIR):
    """Bring the local copy to the released state. Returns (manifest, ETag), (None, None) before the first release."""
    manifest, etag = store.read_json(manifest_key(gebiet))
    if manifest is None:
        logging.info(f"Noch keine Freigabe für {gebiet} in S3")
        return None, None
    outdated = {folder / name: info for name, info in manifest["dateien"].items()
                if not s3_store.same_content(folder / name, info)}
    if outdated:
        store.fetch(outdated)
    write_local_manifest(manifest, folder)
    logging.info(f"Freigegebener Stand {gebiet} vom {manifest['freigegeben_am']} ({manifest['freigegeben_von']}): "
                 f"{len(outdated)} von {len(manifest['dateien'])} Dateien geladen")
    return manifest, etag


def publish(gebiet, files, details, previous, etag, store):
    """Release `files` ({name: local path}) with `details` for the manifest. `previous`, `etag`: the state the gate
    compared with, from fetch(). Returns the new manifest. Raises s3_store.ChangedMeanwhile when somebody else released
    since. The local copy stays as it is, fetch() updates it."""
    if store.read_json(manifest_key(gebiet))[1] != etag:
        raise s3_store.ChangedMeanwhile(manifest_key(gebiet))
    known = (previous or {}).get("dateien", {})
    versions = {name: known[name] if s3_store.same_content(path, known.get(name))
                else store.upload(path, s3_store.object_key(prefix(gebiet), name)) for name, path in files.items()}
    manifest = {"gebiet": gebiet, **details, "dateien": versions}
    try:
        store.write_json(manifest_key(gebiet), manifest, etag)
    except s3_store.ChangedMeanwhile:
        # boto3 repeats a request whose answer got lost; then the manifest in the way is this one
        if store.read_json(manifest_key(gebiet))[0] != manifest:
            raise
    return manifest


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gebiet", default="berlin")
    args = parser.parse_args()
    manifest, _ = fetch(args.gebiet, s3_store.open_store())
    if manifest:
        logging.info(f"Für die Apps: {RELEASED_DIR}")


if __name__ == "__main__":
    main()
