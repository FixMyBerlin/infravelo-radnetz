#!/usr/bin/env python3
"""
release_notice.py
--------------------------------------------------------------------
Tells the Netzanpassungen app that a newer input file was released. The files themselves lie in a private bucket, so
the release writes only two dates to a public place the app can read without a login:

    branch `freigabe-stand` of this repo on GitHub, file netzanpassungen_<gebiet>.json
    {"gebiet": …, "erzeugt_am": …, "freigegeben_am": …}

A branch of its own, because the notice must not wait for the next push of `main`. It holds only these files, one
commit per release, and shares no history with `main`. The commit is made without touching the checkout, the index or
any local branch, and only this commit is pushed.

The release gate (compare_app_input.py --freigeben) calls publish(). When the push fails, the release still counts;
the app just does not report it. An older date never replaces a newer one. By hand, for the released state in S3:

    .venv/bin/python netzanpassungen/release_notice.py [--gebiet berlin]
"""

import argparse
import json
import logging
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent))
import shared_release  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REMOTE = "origin"
BRANCH = "freigabe-stand"
TIMEOUT_S = 60


def file_name(gebiet):
    return f"netzanpassungen_{gebiet}.json"


def git(*args, path, text_in=None):
    """Output of a git command; raises CalledProcessError or TimeoutExpired. Never asks for a password."""
    return subprocess.run(["git", *args], cwd=path, input=text_in, capture_output=True, text=True, check=True,
                          timeout=TIMEOUT_S, env={**os.environ, "GIT_TERMINAL_PROMPT": "0"}).stdout.strip()


def push_state(gebiet, state, path, remote=REMOTE):
    """One commit with the state file of the area on top of the branch, the files of other areas stay. Nothing happens
    when the branch names a newer file already (another person released meanwhile)."""
    parent = git("ls-remote", remote, f"refs/heads/{BRANCH}", path=path).split("\t")[0]
    others = []
    if parent:
        git("fetch", "--quiet", "--no-tags", remote, parent, path=path)
        files = git("ls-tree", parent, path=path).splitlines()
        others = [line for line in files if line.split("\t", 1)[1] != file_name(gebiet)]
        if len(others) < len(files):
            known = json.loads(git("show", f"{parent}:{file_name(gebiet)}", path=path))["erzeugt_am"]
            if datetime.fromisoformat(known) > datetime.fromisoformat(state["erzeugt_am"]):
                logging.info(f"Auf GitHub steht schon ein neueres Netz (erzeugt {known})")
                return
    blob = git("hash-object", "-w", "--stdin", path=path, text_in=json.dumps(state, indent=1) + "\n")
    tree = git("mktree", path=path, text_in="\n".join([*others, f"100644 blob {blob}\t{file_name(gebiet)}"]) + "\n")
    commit = git("commit-tree", tree, *(["-p", parent] if parent else []), "-m",
                 f"Release of the input file for {gebiet}, built {state['erzeugt_am']}", path=path)
    git("push", "--quiet", remote, f"{commit}:refs/heads/{BRANCH}", path=path)


def publish(gebiet, erzeugt_am, freigegeben_am, path=ROOT, remote=REMOTE):
    """Whether the app can now see the release. A failure is only a warning, the release itself is done."""
    try:
        push_state(gebiet, {"gebiet": gebiet, "erzeugt_am": erzeugt_am, "freigegeben_am": freigegeben_am}, path, remote)
    except (subprocess.SubprocessError, OSError, ValueError, KeyError) as error:
        logging.warning(f"Das Datum der Freigabe ist nicht auf GitHub (Branch {BRANCH}): "
                        f"{(getattr(error, 'stderr', None) or str(error)).strip()}")
        return False
    logging.info(f"Datum der Freigabe auf GitHub, Branch {BRANCH}: Die App meldet jetzt, dass es ein neues Netz gibt")
    return True


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--gebiet", default="berlin")
    args = parser.parse_args()
    manifest, _ = shared_release.fetch(args.gebiet, shared_release.s3_store.open_store())
    if manifest is None:
        return 1
    return 0 if publish(args.gebiet, manifest["erzeugt_am"], manifest["freigegeben_am"]) else 1


if __name__ == "__main__":
    sys.exit(main())
