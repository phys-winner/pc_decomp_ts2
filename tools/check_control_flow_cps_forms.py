"""Verify additive CPS input authenticity and exact continuation entries."""
import copy,json,tempfile
from pathlib import Path
import lift_castaway_resolver as resolver
ROOT=resolver.ROOT
spec=json.loads((ROOT/'config/Castaway.json').read_bytes())
graph,sites,_,_=resolver.read_graph(spec,ROOT/spec['file'])
original={pc:i.bytes for pc,i in sites.items()}
merged_graph,merged=resolver.apply_supplement(spec,graph,sites,ROOT/spec['file'])
blocks=resolver.make_blocks(merged,resolver.graph_entries(merged_graph),merged_graph['edges'])
supp=json.loads((ROOT/spec['resolver_supplement']).read_bytes())
assert set(supp['entries'])<=blocks.keys()
assert {pc:i.bytes for pc,i in sites.items()}==original
assert all(merged[pc].bytes==data for pc,data in original.items())
assert len(merged)==len(sites)+supp['coverage']['new_sites']
for pc in(0x01D9A67B,0x01622155,0x016A02D2,0x022801E0,0x022801E6,0x022801F8,0x022801FE,0x02280204):
    assert pc in blocks
with tempfile.TemporaryDirectory(prefix='s2-cps-input-')as name:
    path=Path(name)/'supplement.json'
    cases=[]
    bad=copy.deepcopy(supp);bad['source_sha256']='0'*64;cases.append(bad)
    bad=copy.deepcopy(supp);first=next(iter(bad['sites']));raw=bytearray.fromhex(bad['sites'][first]);raw[0]^=1;bad['sites'][first]=raw.hex();cases.append(bad)
    bad=copy.deepcopy(supp);bad['entries'].append(0xf0000000);bad['entries'].sort();cases.append(bad)
    for bad in cases:
        path.write_text(json.dumps(bad),encoding='utf-8')
        try:resolver.apply_supplement(dict(spec,resolver_supplement=str(path)),graph,sites,ROOT/spec['file'])
        except ValueError:pass
        else:raise AssertionError('Invalid supplement accepted')
print('PASS CPS supplement:',supp['coverage']['new_sites'],'original sites;',len(blocks),'blocks; eight exact continuations; original graph unchanged; three invalid inputs rejected')
