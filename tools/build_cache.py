"""Generate a standalone dashboard using deterministic synthetic access groups."""
import json
from pathlib import Path
from cache_sweep import Cache, LAYOUTS, MIB, POLICIES

def demo():
    rows = []
    for layout in LAYOUTS:
        for mib in (0,1,4,16):
            for policy in POLICIES if mib else ('row',):
                c = Cache(policy,layout,mib*MIB,list(range(8192)))
                for i in range(2):
                    for chunk in range(2):
                        group = [tuple(range(t*16,t*16+16)) for t in range(1024)]
                        c.observe('first' if not chunk else 'next',group)
                    for t in range(1024):
                        base = (t%256 if t%3 else t+1024)*16
                        c.observe('decode',[tuple(range(base,base+16))])
                rows.extend(c.summary())
    return dict(schema='cache-1',source='synthetic',trace='synthetic',rows=rows)

if __name__ == '__main__':
    template = Path('workbench/cache.html').read_text()
    Path('cache.html').write_text(template.replace('/*SAMPLE*/',json.dumps(demo(),separators=(',',':'))))
