#!/usr/bin/env bash
# Usage: profile.sh OUTDIR workload-command args...
set -euo pipefail
out=${1:?new output directory required}
shift
(( $# > 0 )) || exit 2
mkdir "$out"
base=${BASE_URL:-http://127.0.0.1:8080}
npu-smi info >"$out/devices.txt"
msprof --help >"$out/msprof-help.txt" 2>&1 || true
python3 -m pip list >"$out/packages.txt"
lscpu >"$out/lscpu.txt"
lsblk -o NAME,MODEL,SIZE,ROTA,TRAN >"$out/storage.txt"
curl -fsS "$base/v1/models" >"$out/models.json"
stop(){ curl -fsS -X POST "$base/stop_profile" >"$out/stop.txt"; }
curl -fsS -X POST "$base/start_profile" >"$out/start.txt"
trap stop EXIT
date -u +%FT%TZ >"$out/window.txt"
"$@" >"$out/workload.log" 2>&1
date -u +%FT%TZ >>"$out/window.txt"
