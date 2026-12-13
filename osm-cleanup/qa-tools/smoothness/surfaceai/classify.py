"""Classify Mapillary images with the SurfaceAI models: road type, surface type, surface quality.

Reads image ids from Maid task lists (GeoJSON, `mapillary` of each task) or from text files (one id per
line), downloads each image through the Mapillary Graph API and stores one row per image (and per view
of a 360° photo) in a SQLite file. A second run only does the images that are missing; images that
failed are tried again up to `--max-attempts` times.

The SurfaceAI repository is only read: its model code (`src/modules/Models.py`, `src/modules/pano.py`),
the global config and the weights in `models/`.

    uv run --project smoothness/surfaceai python smoothness/surfaceai/classify.py \
        --input ../smoothness-2026-12/maid/rvn-smoothness-2026-12-1.json
"""

import argparse
import concurrent.futures
import io
import json
import os
import queue
import sqlite3
import sys
import threading
import time
from pathlib import Path

# Hard cap for the GPU memory of PyTorch on Apple Silicon, as a share of the memory macOS recommends
# for the GPU. Without it PyTorch may take more than the Mac has (default ratio 1.7): on 2026-11-18 a
# full run grew to 21.5 GB of 24 GB and the Mac only swapped. With the cap a too large batch fails
# with an error instead. Must be set before torch is imported.
os.environ.setdefault("PYTORCH_MPS_HIGH_WATERMARK_RATIO", "0.5")
os.environ.setdefault("PYTORCH_MPS_LOW_WATERMARK_RATIO", "0.3")

import requests  # noqa: E402
import torch  # noqa: E402
from PIL import Image

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
REPO = PROJECT.parent.parent.parent
# The SurfaceAI repository next to this one
DEFAULT_SURFACEAI = REPO.parent / "SurfaceAI-road_network_classification"
DEFAULT_DB = PROJECT / "data" / "surfaceai" / "classifications.sqlite"
GRAPH_URL = "https://graph.mapillary.com/"
FIELDS = "id,captured_at,is_pano,thumb_1024_url,thumb_2048_url,quality_score,compass_angle,computed_compass_angle"
METADATA_BATCH = 50
# The Graph API: at most this many requests per second (metadata). Image files come from the CDN.
GRAPH_REQUESTS_PER_SECOND = 3
DOWNLOAD_WORKERS = 6
CHUNK = 48
# Views per forward pass. A chunk of 48 360° photos gives 192 views; they go to the GPU in slices of this size.
MAX_VIEWS = 32
# Views cut out of a 360° photo: yaw relative to the centre of the photo, looking straight ahead
PANO_YAWS = {"front": 0, "right": 90, "back": 180, "left": 270}

SCHEMA = """
CREATE TABLE IF NOT EXISTS images (
  image_id TEXT PRIMARY KEY,
  status TEXT NOT NULL,            -- ok | gone | no_image | error
  captured_at INTEGER,             -- ms
  is_pano INTEGER,
  quality_score REAL,
  compass_angle REAL,
  attempts INTEGER NOT NULL DEFAULT 0,
  error TEXT,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS predictions (
  image_id TEXT NOT NULL,
  view TEXT NOT NULL,              -- '' for a normal photo, front/right/back/left for a 360° photo
  road_type TEXT NOT NULL,
  road_prob REAL NOT NULL,
  road_probs TEXT NOT NULL,        -- JSON {class: probability}
  surface TEXT NOT NULL,
  surface_prob REAL NOT NULL,
  surface_probs TEXT NOT NULL,
  quality REAL,                    -- 1 excellent ... 5 very_bad; null when the surface has no model
  PRIMARY KEY (image_id, view)
);
"""


def log(message):
    print(f"[surfaceai {time.strftime('%H:%M:%S')}] {message}", flush=True)


def read_token():
    token = os.environ.get("MAPILLARY_TOKEN")
    if token:
        return token
    env = PROJECT.parent / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith("MAPILLARY_TOKEN="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise SystemExit("MAPILLARY_TOKEN is missing in .env")


def read_ids(paths):
    ids = []
    for path in paths:
        text = Path(path).read_text()
        if path.endswith(".geojson") or path.endswith(".json"):
            data = json.loads(text)
            if isinstance(data, list):
                ids.extend(str(value) for value in data)
            else:
                for feature in data.get("features", []):
                    ids.extend(str(value) for value in feature["properties"].get("mapillary", []))
        else:
            ids.extend(line.strip() for line in text.splitlines() if line.strip())
    seen = set()
    return [i for i in ids if i.isdigit() and not (i in seen or seen.add(i))]


# --- Mapillary ---


class Graph:
    def __init__(self, token):
        self.token = token
        self.session = requests.Session()
        self.lock = threading.Lock()
        self.next_at = 0.0
        self.requests = 0

    def _polite(self):
        with self.lock:
            wait = self.next_at - time.monotonic()
            self.next_at = max(self.next_at, time.monotonic()) + 1 / GRAPH_REQUESTS_PER_SECOND
        if wait > 0:
            time.sleep(wait)

    def get(self, params, attempts=5):
        """JSON of a Graph API request; None for an object that does not exist. Retries with backoff."""
        last = ""
        for attempt in range(attempts):
            self._polite()
            try:
                response = self.session.get(
                    GRAPH_URL, params={**params, "access_token": self.token}, timeout=60
                )
                self.requests += 1
                data = response.json()
                if response.ok and "error" not in data:
                    return data
                error = data.get("error", {}) if isinstance(data, dict) else {}
                if response.status_code == 400 and error.get("code") == 100:
                    return None
                last = f"{response.status_code} {error.get('message', '')}"
            except (requests.RequestException, ValueError) as exc:
                last = type(exc).__name__
            time.sleep(min(60, 2 ** attempt * 2))
        raise RuntimeError(f"Graph API failed: {last}")

    def metadata(self, ids):
        """{id: metadata or None (gone)} for up to 50 ids; a batch with a gone id fails as a whole, then one by one."""
        data = self.get({"ids": ",".join(ids), "fields": FIELDS})
        if data is not None:
            return {i: data.get(i) for i in ids}
        result = {}
        for i in ids:
            result[i] = self.get({"ids": i, "fields": FIELDS})
            result[i] = result[i].get(i) if result[i] else None
        return result


def download(session, url, attempts=4):
    last = ""
    for attempt in range(attempts):
        try:
            response = session.get(url, timeout=60)
            if response.ok:
                return response.content
            last = str(response.status_code)
            if response.status_code in (403, 404):
                break
        except requests.RequestException as exc:
            last = type(exc).__name__
        time.sleep(2 ** attempt * 2)
    raise RuntimeError(f"download failed: {last}")


# --- Models ---


class Classifier:
    def __init__(self, surfaceai_root):
        sys.path.insert(0, str(surfaceai_root / "src"))
        sys.path.insert(0, str(surfaceai_root / "src" / "modules"))
        from Models import ModelInterface  # noqa: E402  (SurfaceAI)
        import pano  # noqa: E402  (SurfaceAI)

        self.pano = pano
        config = json.loads((surfaceai_root / "configs" / "00_global_config.json").read_text())
        config["model_root"] = str(surfaceai_root / config["model_root"])
        self.interface = ModelInterface(config)
        self.device = self.interface.device
        models = config["models"]
        self.road_model, self.road_classes = self._load(models["road_type"])
        self.surface_model, self.surface_classes = self._load(models["surface_type"])
        self.quality_models = {
            surface: self._load(path)[0] for surface, path in models["surface_quality"].items()
        }
        self.road_transform = self.interface.transform(**self.interface.transform_road_type)
        self.surface_transform = self.interface.transform(**self.interface.transform_surface)
        log(f"models loaded on {self.device}")

    def _load(self, path):
        model, class_to_idx, _ = self.interface.load_model(path)
        model.to(self.device)
        model.eval()
        classes = [name for name, _ in sorted(class_to_idx.items(), key=lambda item: item[1])]
        return model, classes

    @staticmethod
    def road_name(raw):
        # '1_2_bicycle__1_2_cycleway' -> 'cycleway'
        name = raw.split("__")[-1].split("_", 2)[-1]
        return "no_street" if name == "all" else name

    def views(self, img, is_pano):
        if is_pano and self.pano.is_equirectangular(img):
            return [(name, self.pano.perspective_view(img, yaw)) for name, yaw in PANO_YAWS.items()]
        return [("", img)]

    def classify(self, images):
        """images: list of PIL images. Returns one dict per image, in slices of MAX_VIEWS."""
        results = []
        for start in range(0, len(images), MAX_VIEWS):
            results.extend(self._classify(images[start : start + MAX_VIEWS]))
            if self.is_mps:
                # Give the cached GPU memory back after each slice, so it cannot pile up
                torch.mps.empty_cache()
        return results

    @property
    def is_mps(self):
        return str(self.device).startswith("mps")

    def memory(self):
        """GPU memory of PyTorch in GB, for the progress log."""
        if not self.is_mps:
            return ""
        return f", GPU {torch.mps.driver_allocated_memory() / 1e9:.1f} GB"

    @torch.no_grad()
    def _classify(self, images):
        if not images:
            return []
        road_in = torch.stack([self.road_transform(img) for img in images]).to(self.device)
        surface_in = torch.stack([self.surface_transform(img) for img in images]).to(self.device)
        road_p = torch.softmax(self.road_model(road_in), dim=1).cpu()
        surface_p = torch.softmax(self.surface_model(surface_in), dim=1).cpu()
        surface_idx = surface_p.argmax(dim=1).tolist()
        quality = [None] * len(images)
        by_surface = {}
        for i, idx in enumerate(surface_idx):
            by_surface.setdefault(self.surface_classes[idx], []).append(i)
        for surface, indices in by_surface.items():
            model = self.quality_models.get(surface)
            if model is None:
                continue
            values = model(surface_in[indices]).flatten().cpu().tolist()
            for i, value in zip(indices, values):
                quality[i] = round(value, 4)
        results = []
        for i in range(len(images)):
            road_probs = {
                self.road_name(name): round(p, 4) for name, p in zip(self.road_classes, road_p[i].tolist())
            }
            surface_probs = {
                name: round(p, 4) for name, p in zip(self.surface_classes, surface_p[i].tolist())
            }
            road = max(road_probs, key=road_probs.get)
            surface = self.surface_classes[surface_idx[i]]
            results.append(
                {
                    "road_type": road,
                    "road_prob": road_probs[road],
                    "road_probs": road_probs,
                    "surface": surface,
                    "surface_prob": surface_probs[surface],
                    "surface_probs": surface_probs,
                    "quality": quality[i],
                }
            )
        return results


# --- Store ---


def open_db(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.executescript(SCHEMA)
    return db


def todo_ids(db, ids, max_attempts):
    done = {
        row[0]
        for row in db.execute(
            "SELECT image_id FROM images WHERE status IN ('ok', 'gone', 'no_image') OR attempts >= ?",
            (max_attempts,),
        )
    }
    return [i for i in ids if i not in done]


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def save_status(db, image_id, status, meta=None, error=None):
    meta = meta or {}
    db.execute(
        """INSERT INTO images (image_id, status, captured_at, is_pano, quality_score, compass_angle, attempts, error, updated_at)
           VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?)
           ON CONFLICT(image_id) DO UPDATE SET status = excluded.status, captured_at = excluded.captured_at,
             is_pano = excluded.is_pano, quality_score = excluded.quality_score, compass_angle = excluded.compass_angle,
             attempts = images.attempts + 1, error = excluded.error, updated_at = excluded.updated_at""",
        (
            image_id,
            status,
            meta.get("captured_at"),
            int(bool(meta.get("is_pano"))) if meta else None,
            meta.get("quality_score"),
            meta.get("computed_compass_angle", meta.get("compass_angle")),
            error,
            now(),
        ),
    )


def save_predictions(db, image_id, rows):
    db.execute("DELETE FROM predictions WHERE image_id = ?", (image_id,))
    for view, result in rows:
        db.execute(
            "INSERT INTO predictions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                image_id,
                view,
                result["road_type"],
                result["road_prob"],
                json.dumps(result["road_probs"]),
                result["surface"],
                result["surface_prob"],
                json.dumps(result["surface_probs"]),
                result["quality"],
            ),
        )


# --- Run ---


def fetch_chunk(graph, session, ids, keep_dir):
    """Metadata and image bytes of a chunk. Returns [(id, meta, bytes | None, error | None)]."""
    metas = {}
    for start in range(0, len(ids), METADATA_BATCH):
        batch = ids[start : start + METADATA_BATCH]
        try:
            metas.update(graph.metadata(batch))
        except RuntimeError as exc:
            for i in batch:
                metas[i] = exc
    def one(image_id):
        meta = metas.get(image_id)
        if isinstance(meta, Exception):
            return image_id, {}, None, str(meta)
        if meta is None:
            return image_id, None, None, None
        url = meta.get("thumb_2048_url") if meta.get("is_pano") else meta.get("thumb_1024_url")
        url = url or meta.get("thumb_1024_url")
        if not url:
            return image_id, meta, None, "no_image"
        try:
            content = download(session, url)
        except RuntimeError as exc:
            return image_id, meta, None, str(exc)
        if keep_dir:
            target = keep_dir / f"{image_id}.jpg"
            if not target.exists():
                target.write_bytes(content)
        return image_id, meta, content, None

    with concurrent.futures.ThreadPoolExecutor(DOWNLOAD_WORKERS) as pool:
        return list(pool.map(one, ids))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", action="append", required=True, help="task list GeoJSON, JSON array or text file of ids")
    parser.add_argument("--db", default=str(DEFAULT_DB))
    parser.add_argument("--surfaceai", default=str(DEFAULT_SURFACEAI))
    parser.add_argument("--limit", type=int, default=None, help="only the first N images still to do")
    parser.add_argument("--keep-images", default=None, help="folder to keep the downloaded JPEGs in")
    parser.add_argument("--max-attempts", type=int, default=3)
    args = parser.parse_args()

    ids = read_ids(args.input)
    db = open_db(Path(args.db))
    todo = todo_ids(db, ids, args.max_attempts)
    if args.limit is not None:
        todo = todo[: args.limit]
    log(f"{len(ids)} image ids, {len(todo)} to do")
    if not todo:
        return
    keep_dir = Path(args.keep_images) if args.keep_images else None
    if keep_dir:
        keep_dir.mkdir(parents=True, exist_ok=True)

    classifier = Classifier(Path(args.surfaceai))
    graph = Graph(read_token())
    session = requests.Session()
    chunks = [todo[i : i + CHUNK] for i in range(0, len(todo), CHUNK)]
    fetched = queue.Queue(maxsize=3)

    def producer():
        for chunk in chunks:
            fetched.put(fetch_chunk(graph, session, chunk, keep_dir))
        fetched.put(None)

    threading.Thread(target=producer, daemon=True).start()
    started = time.monotonic()
    counts = {"ok": 0, "gone": 0, "no_image": 0, "error": 0}
    done = 0
    while (items := fetched.get()) is not None:
        batch_views, owners = [], []
        for image_id, meta, content, error in items:
            if meta is None:
                save_status(db, image_id, "gone")
                counts["gone"] += 1
                continue
            if error == "no_image":
                save_status(db, image_id, "no_image", meta)
                counts["no_image"] += 1
                continue
            if error:
                save_status(db, image_id, "error", meta, error)
                counts["error"] += 1
                continue
            try:
                img = Image.open(io.BytesIO(content)).convert("RGB")
                views = classifier.views(img, bool(meta.get("is_pano")))
            except Exception as exc:  # broken image file
                save_status(db, image_id, "error", meta, f"image: {type(exc).__name__}")
                counts["error"] += 1
                continue
            for view, view_img in views:
                batch_views.append(view_img)
                owners.append((image_id, view, meta))
        results = classifier.classify(batch_views)
        per_image = {}
        for (image_id, view, meta), result in zip(owners, results):
            per_image.setdefault(image_id, (meta, []))[1].append((view, result))
        for image_id, (meta, rows) in per_image.items():
            save_predictions(db, image_id, rows)
            save_status(db, image_id, "ok", meta)
            counts["ok"] += 1
        db.commit()
        done += len(items)
        elapsed = time.monotonic() - started
        rate = done / elapsed if elapsed else 0
        eta = (len(todo) - done) / rate / 60 if rate else 0
        log(
            f"{done}/{len(todo)} images, {rate:.2f}/s, ETA {eta:.0f} min, {json.dumps(counts)}, {graph.requests} API requests"
            f"{classifier.memory()}"
        )
    log(f"done in {(time.monotonic() - started) / 60:.1f} min: {json.dumps(counts)}")


if __name__ == "__main__":
    main()
