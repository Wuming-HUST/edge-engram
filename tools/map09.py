"""Read-only discovery of v09 patch points in explicit internal source files."""
import argparse
import ast
import hashlib
import json
from pathlib import Path

WATCH = ('replay','ticket','slot','sync','consume','reclaim','observed','sample','deliver',
         'reserve','cancel','publish','release','query','record','wait','lookup','ngram',
         'host','copy_','to','item','cpu','tolist','abort','finish','attest','trial')


def scan(path):
    raw = path.read_bytes()
    tree = ast.parse(raw,filename=str(path))
    hits = []

    class Visitor(ast.NodeVisitor):
        def __init__(self):
            self.scope = []

        def scope_node(self,node):
            self.scope.append(node.name)
            if any(s in node.name.lower() for s in WATCH if s!='to'):
                hits.append([node.lineno,'.'.join(self.scope),'definition'])
            self.generic_visit(node)
            self.scope.pop()

        visit_FunctionDef = visit_AsyncFunctionDef = visit_ClassDef = scope_node

        def visit_Call(self,node):
            name = getattr(node.func,'attr',getattr(node.func,'id',''))
            if name=='to' or any(s in name.lower() for s in WATCH if s!='to'):
                hits.append([node.lineno,'.'.join(self.scope),name])
            self.generic_visit(node)

    Visitor().visit(tree)
    return dict(file=str(path.resolve()),sha256=hashlib.sha256(raw).hexdigest(),hits=sorted(hits))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('output',type=Path)
    p.add_argument('files',type=Path,nargs='+')
    args=p.parse_args()
    sources=[scan(f) for f in args.files]
    with args.output.open('x') as f:
        json.dump(sources,f,indent=2)
