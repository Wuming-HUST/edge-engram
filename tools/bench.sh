#!/usr/bin/env bash
set -euo pipefail
tools=$(cd "$(dirname "$0")" && pwd)
mkdir "$1"
cd "$1"
base=https://modelscope.cn/models/Eco-Tech/Qwen4-35B-A3B-w4a8c8/resolve/master
curl -fsSL "$base/tokenizer-compat/tokenizer.json" -o tokenizer.json
curl -fsSL -r 8272-8551 --max-filesize 280 "$base/quant_model_weights-00009-of-00014.safetensors" -o params
curl -fsSL https://raw.githubusercontent.com/openai/human-eval/master/data/HumanEval.jsonl.gz -o he.gz
curl -fsSL https://raw.githubusercontent.com/openai/grade-school-math/master/grade_school_math/data/test.jsonl -o gsm
python3 - <<'PY'
import hashlib,pathlib
for f,h in [('he.gz','b796127e635a67f93fb35c04f4cb03cf06f38c8072ee7cee8833d7bee06979ef'),('gsm','3730d312f6e3440559ace48831e51066acaca737f6eabec99bccb9e4b3c39d14')]:
    assert hashlib.sha256(pathlib.Path(f).read_bytes()).hexdigest()==h
PY
for s in he gsm;do
 file=gsm
 if [[ "$s" == he ]]; then file=he.gz;fi
 python3 "$tools/trace.py" "$s" "$file" "$s.trace"
 for c in 0 1 16 128 2000;do python3 "$tools/replay.py" "$s.trace" --cache-mb "$c";done
 python3 "$tools/replay.py" "$s.trace" --cache-mb 2000 --reset
 for c in 0 128;do python3 "$tools/replay.py" "$s.trace" --chunk 4096 --cache-mb "$c";done
done
