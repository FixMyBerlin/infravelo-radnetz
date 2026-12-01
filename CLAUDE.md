# Notes for agents

- Shell scripts must run on macOS (`/bin/bash` 3.2, BSD tools) and Linux (GNU). No `declare -A`, `mapfile`, `${x,,}`; expand possibly empty arrays under `set -u` as `${a[@]+"${a[@]}"}`; no `realpath -m`/`--relative-to`, `readlink -f`, `date -d`, `sed -i`, `grep -P`. Check with `/bin/bash -n script.sh` and a run under `/bin/bash`.
