# Notes for agents

- Shell scripts must run on macOS (`/bin/bash` 3.2, BSD tools) and Linux (GNU). No `declare -A`, `mapfile`, `${x,,}`; expand possibly empty arrays under `set -u` as `${a[@]+"${a[@]}"}`; no `realpath -m`/`--relative-to`, `readlink -f`, `date -d`, `sed -i`, `grep -P`. Check with `/bin/bash -n script.sh` and a run under `/bin/bash`.
- `.gitignore`: one per top-level folder (`data/`, `processing/`, …), listing each ignored file with a leading `/`; a folder only where its content changes from run to run (logs, dated runs). No patterns like `*.gpkg`. The root `.gitignore` holds only tools and system files. A new output file goes into the `.gitignore` of its top-level folder.
