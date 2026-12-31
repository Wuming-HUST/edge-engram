#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
python3 -B tools/build_cache.py
python3 - <<'PY'
import subprocess,re
from pathlib import Path
pages={'README':'总计划','tiers':'分层卸载','GUIDE':'指南','execution11':'计划 11','cpu11':'核预算','execution10':'计划 10','execution09':'计划 09','implementation09':'代码 09','guide08':'旧命令','execution08':'专项 08','handoff':'交班','edge':'单 die 07','a2':'A2 探针','validation':'执行','next':'协议','capture':'采集','profiling':'映射','storage':'存储','acceptance':'验收','workbench':'建模'}
html='''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>边端 Engram 分层卸载</title>
<style>
body{margin:auto;max-width:1100px;padding:0 4% 8%;font:16px/1.75 system-ui;color:#183347;background:#f6f9fa}
nav{position:sticky;top:0;background:#153748;padding:13px;border-radius:0 0 10px 10px;display:flex;justify-content:space-evenly;flex-wrap:wrap;gap:6px}nav a{color:white;text-decoration:none}section{scroll-margin-top:72px;margin-top:24px;padding:3%;background:white;border-radius:14px;overflow:auto}h1{font-size:1.7em;border-bottom:3px solid #128477}h2{color:#116e66;font-size:1.24em;margin-top:2em}a{color:#116e66}table{border-collapse:collapse;min-width:650px;width:100%;font-size:0.93em}th,td{padding:10px;border-bottom:1px solid #d8e4ea;text-align:left;vertical-align:top}th{background:#e6f3f2}li{margin:.6em 0}pre{padding:12px;overflow:auto;background:#edf3f5}code{overflow-wrap:anywhere}colgroup{display:none}
</style><nav>'''+''.join(f'<a href="#{p}">{t}</a>' for p,t in pages.items())+'</nav>'
flags=subprocess.check_output(['pandoc','--help'],text=True)
highlight='--syntax-highlighting=none' if '--syntax-highlighting' in flags else '--no-highlight'
for p in pages:
    s=Path(p+'.md').read_text()
    for k in pages:s=s.replace(']('+k+'.md)','](#'+k+')')
    body=subprocess.check_output(['pandoc','-f','gfm','-t','html5',highlight],input=s,text=True)
    body=re.sub(r'<tr class="(?:odd|even|header)">','<tr>',body)
    html+=f'<section id="{p}">'+re.sub(r' id="[^"]+"','',body)+'</section>'
Path('index.html').write_text(html+'</html>')
PY
