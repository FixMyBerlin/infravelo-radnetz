#!/usr/bin/env python3
"""
Lädt die Prüfliste „Foto-Befahrung“ von TILDA Production nach befahrungsbedarf/data/pruefliste.geojson.

Höchstens einmal am Tag: Liegt schon eine Prüfliste von heute vor, lädt das Skript nichts (--neu erzwingt es,
etwa direkt nach dem Hochladen neuer Einträge). Ohne Token oder bei einem Fehler bleibt die gespeicherte Liste
stehen und das Skript endet mit einer Warnung, nicht mit einem Fehler, damit der Lieferlauf weiterläuft. Eine
Antwort mit deutlich weniger Einträgen als die gespeicherte Liste ersetzt sie nicht (MIN_SHARE_PERCENT).

Quelle: das Werkzeug review_entries_list des TILDA-MCP-Endpunkts (https://tilda-geo.de/mcp), eine einzelne
JSON-RPC-Anfrage. Der Endpunkt braucht das MCP-Token eines Admins (TILDA_MCP_TOKEN in .env, siehe
.env.example); es ist geheim und landet nie in Logs oder Dateien.

OUTPUT:
- data/pruefliste.geojson: Einträge mit id, status, source und data (darin osm_ids)
- data/pruefliste.json: geladen (Zeitpunkt), Anzahl der Einträge

Verwendung:
    .venv/bin/python befahrungsbedarf/download_pruefliste.py          # laden, wenn nicht schon heute geladen
    .venv/bin/python befahrungsbedarf/download_pruefliste.py --neu    # immer laden
"""

import argparse
import json
import os
import sys
from datetime import date, datetime
from pathlib import Path

import requests

BASE_DIR = Path(__file__).resolve().parent
ENV_PATH = BASE_DIR.parent / '.env'
LIST_PATH = BASE_DIR / 'data' / 'pruefliste.geojson'
META_PATH = LIST_PATH.with_suffix('.json')

MCP_URL = 'https://tilda-geo.de/mcp'
REGION = 'infravelo'
LIST_ID = 1  # Prüfliste „Foto-Befahrung“
ENV_KEY = 'TILDA_MCP_TOKEN'
# Die neue Liste ersetzt die gespeicherte nur, wenn sie mindestens so viele Prozent ihrer Einträge hat; Einträge
# werden kaum gelöscht, eine viel kürzere Antwort ist ein Fehler. MIN_SHARE_PERCENT=0 schaltet die Prüfung ab.
MIN_SHARE_PERCENT = int(os.environ.get('MIN_SHARE_PERCENT', '95'))


def read_token() -> str | None:
    if os.environ.get(ENV_KEY):
        return os.environ[ENV_KEY].strip().strip('"\'')
    if ENV_PATH.exists():
        for line in ENV_PATH.read_text(encoding='utf-8').splitlines():
            if line.startswith(f'{ENV_KEY}='):
                return line.split('=', 1)[1].strip().strip('"\'') or None
    return None


def read_meta() -> dict:
    """pruefliste.json; leer, wenn sie fehlt oder kaputt ist."""
    try:
        meta = json.loads(META_PATH.read_text())
        return meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        return {}


def loaded_today() -> bool:
    return LIST_PATH.exists() and str(read_meta().get('geladen', ''))[:10] == date.today().isoformat()


def write_atomic(path: Path, text: str):
    """Schreibt erst eine Datei daneben und benennt sie dann um, damit nie eine halbe Datei stehen bleibt."""
    tmp = path.with_name(f'.{path.name}.tmp')
    tmp.write_text(text)
    tmp.replace(path)


def fetch_entries(token: str) -> dict:
    """Die Einträge als FeatureCollection. Fehlermeldungen ohne Token und ohne Antworttext des Servers."""
    request = {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
               'params': {'name': 'review_entries_list', 'arguments': {'regionSlug': REGION, 'listId': LIST_ID}}}
    response = requests.post(MCP_URL, json=request, timeout=(10, 120), headers={
        'Authorization': f'Bearer {token}', 'Accept': 'application/json, text/event-stream'})
    if response.status_code != 200:
        raise RuntimeError(f'HTTP {response.status_code}')
    result = response.json().get('result') or {}
    text = (result.get('content') or [{}])[0].get('text', '')
    if result.get('isError'):
        raise RuntimeError(text[:200])
    data = json.loads(text)
    collection = data.get('featureCollection', data)
    if not isinstance(collection.get('features'), list):
        raise RuntimeError('Antwort enthält keine FeatureCollection')
    return collection


def main():
    """Endet nie mit einem Fehler: Was auch schiefgeht, der Abgleich rechnet mit der gespeicherten Liste."""
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('--neu', action='store_true', help='auch laden, wenn heute schon geladen')
    args = parser.parse_args()
    try:
        download(args.neu)
    except Exception as error:  # noqa: BLE001 - jeder Fehler lässt die gespeicherte Liste stehen
        print(f'⚠️  Prüfliste nicht geladen ({type(error).__name__}): der Abgleich nutzt die gespeicherte Liste')


def download(force: bool):
    if not force and loaded_today():
        print(f'Prüfliste ist von heute ({META_PATH.name}), nicht neu geladen (--neu erzwingt es)')
        return
    token = read_token()
    if not token:
        print(f'⚠️  {ENV_KEY} fehlt in .env: Prüfliste nicht geladen, der Abgleich nutzt die gespeicherte Liste')
        return
    try:
        collection = fetch_entries(token)
    except (requests.RequestException, RuntimeError, ValueError) as error:
        print(f'⚠️  Prüfliste nicht geladen ({error}): der Abgleich nutzt die gespeicherte Liste')
        return
    count, old = len(collection['features']), int(read_meta().get('eintraege') or 0)
    if count < 1 or count * 100 < old * MIN_SHARE_PERCENT:
        print(f'⚠️  Prüfliste nicht ersetzt: {count} statt bisher {old} Einträge (unter {MIN_SHARE_PERCENT} %). Der '
              'Abgleich nutzt die gespeicherte Liste; MIN_SHARE_PERCENT=0 erzwingt es.')
        return
    LIST_PATH.parent.mkdir(exist_ok=True)
    write_atomic(LIST_PATH, json.dumps(collection, ensure_ascii=False))
    meta = {'geladen': datetime.now().isoformat(timespec='seconds'), 'eintraege': count,
            'quelle': f'{MCP_URL} review_entries_list region={REGION} listId={LIST_ID}'}
    write_atomic(META_PATH, json.dumps(meta, indent=2, ensure_ascii=False) + '\n')
    print(f"Prüfliste geladen: {meta['eintraege']} Einträge → {LIST_PATH}")


if __name__ == '__main__':
    sys.exit(main())
