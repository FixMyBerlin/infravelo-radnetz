#!/usr/bin/env python3
"""
s3_store.py
--------------------------------------------------------------------
The shared S3 bucket of the project (private, versioned): the files that do not belong in the repo.

    statisch/<path in the repo>      input data, fetched once per new version; data/inputs.json (in git) names the
                                     version that counts (data/download_inputs.py)
    generiert/<gebiet>/…             the released state the pipeline built; its manifest.json names the version of each
                                     file that counts (netzanpassungen/shared_release.py)

Every file has one fixed key. An upload replaces it, the bucket keeps the earlier versions. Readers always ask for the
version named in inputs.json or the manifest, never for "the latest", so a half finished upload is never read.

Access: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and S3_BUCKET in .env (see .env.example).
"""

import hashlib
import json
import os
import shutil
import tempfile
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
ENV_PATH = ROOT / ".env"
ENV_KEYS = ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "S3_BUCKET")
REGION = "eu-central-1"


class ChangedMeanwhile(Exception):
    """Somebody else replaced the object since it was read."""


def read_env(path=ENV_PATH):
    """The S3 settings from .env; stops with a clear message if one is missing."""
    values = {}
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip().strip('"').strip("'")
    missing = [key for key in ENV_KEYS if not values.get(key)]
    if missing:
        raise SystemExit(f"{', '.join(missing)} fehlt in {path}. Die Werte stehen in Bitwarden, siehe .env.example.")
    return {key: values[key] for key in ENV_KEYS}


def file_info(path):
    """Size and SHA-256 of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return {"size": os.path.getsize(path), "sha256": digest.hexdigest()}


def same_content(path, info):
    """Whether the local file is the one `info` ({size, sha256, …}) describes."""
    if not info or not Path(path).exists():
        return False
    return file_info(path) == {"size": info["size"], "sha256": info["sha256"]}


def object_key(prefix, relative):
    """Key below `prefix`. macOS writes umlauts in file names in two ways (NFC/NFD), the bucket has one."""
    return unicodedata.normalize("NFC", f"{prefix}/{relative}")


class Store:
    """The bucket. `client`: a boto3 S3 client (tests pass their own)."""

    def __init__(self, client, bucket):
        self.client = client
        self.bucket = bucket

    def read_json(self, key):
        """(content, ETag) of a JSON object, (None, None) when there is none."""
        try:
            answer = self.client.get_object(Bucket=self.bucket, Key=key)
        except Exception as error:
            if error_code(error) == "NoSuchKey":
                return None, None
            raise stop(error, key) from error
        return json.loads(answer["Body"].read().decode("utf-8")), answer["ETag"]

    def write_json(self, key, content, etag):
        """Replace a JSON object, only if it is still the one read with `etag` (None: only if there is none)."""
        condition = {"IfMatch": etag} if etag else {"IfNoneMatch": "*"}
        body = json.dumps(content, ensure_ascii=False, indent=1).encode("utf-8")
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType="application/json", **condition)
        except Exception as error:
            if error_code(error) in ("PreconditionFailed", "ConditionalRequestConflict"):
                raise ChangedMeanwhile(key) from error
            raise stop(error, key) from error

    def upload(self, path, key):
        """Upload a file; returns what names this version: {key, size, sha256, version_id}."""
        body = Path(path).read_bytes()
        try:
            answer = self.client.put_object(Bucket=self.bucket, Key=key, Body=body)
        except Exception as error:
            raise stop(error, key) from error
        if not answer.get("VersionId"):
            raise SystemExit(f"Der Bucket {self.bucket} ist nicht versioniert: Versionierung einschalten")
        return {"key": key, "size": len(body), "sha256": hashlib.sha256(body).hexdigest(),
                "version_id": answer["VersionId"]}

    def fetch(self, files):
        """Download files, {local path: {key, size, sha256, version_id}}. All are checked before the first one is put
        in place, so an abort leaves no mix of old and new."""
        with tempfile.TemporaryDirectory() as folder:
            fetched = []
            for number, (path, info) in enumerate(files.items()):
                temporary = Path(folder) / str(number)
                try:
                    answer = self.client.get_object(Bucket=self.bucket, Key=info["key"], VersionId=info["version_id"])
                    with open(temporary, "wb") as handle:
                        shutil.copyfileobj(answer["Body"], handle)
                except Exception as error:
                    raise stop(error, info["key"]) from error
                if not same_content(temporary, info):
                    raise SystemExit(f"{info['key']} aus S3 hat nicht die erwartete Prüfsumme")
                fetched.append((temporary, Path(path)))
            for temporary, path in fetched:
                path.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(temporary, path)


def error_code(error):
    return (getattr(error, "response", None) or {}).get("Error", {}).get("Code")


def stop(error, key):
    """The message for a failed request. Never holds the access key."""
    return SystemExit(f"S3: {key}: {error_code(error) or type(error).__name__}. Netz und Zugang in .env prüfen "
                      "(siehe .env.example).")


def open_store():
    try:
        import boto3
    except ImportError as error:
        raise SystemExit("boto3 fehlt: .venv/bin/pip install -r requirements.txt") from error

    env = read_env()
    client = boto3.client("s3", region_name=REGION, aws_access_key_id=env["AWS_ACCESS_KEY_ID"],
                          aws_secret_access_key=env["AWS_SECRET_ACCESS_KEY"])
    return Store(client, env["S3_BUCKET"])
