"""Check computed targets against Castaway's actual protected CPS dispatch.

The companion check_control_flow_targets.py audits all four native catalogs.
This check additionally enforces protected returns from source-verified CPS
sites. Cold protected catalog-only targets are reported, and --strict fails
on that bounded frontier as well.
"""
import argparse,json,re
from pathlib import Path
import lift_castaway_resolver as resolver
from check_control_flow_targets import baseaudit,load_spec,write_json,SCANNER_SHA256,TRACER_SHA256
ROOT=resolver.ROOT

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--report',type=Path,default=ROOT/'build/control-flow-targets')
    p.add_argument('--output',type=Path,default=ROOT/'build/control-flow-cps.json')
    p.add_argument('--strict',action='store_true');args=p.parse_args()
    path=args.report/'SimsCS.json'
    if not path.exists():path=args.report/'SimsCS/SimsCS.json'
    audit=json.loads(path.read_bytes());summary=audit['summary'];spec=load_spec('SimsCS')
    assert summary['source_sha256']==spec['sha256']and summary['scanner_sha256']==SCANNER_SHA256 and summary['tracer_sha256']==TRACER_SHA256,'Stale control-flow audit'
    image=baseaudit.Image(spec)
    graph,sites,_,_=resolver.read_graph(spec,ROOT/spec['file'])
    graph,sites=resolver.apply_supplement(spec,graph,sites,ROOT/spec['file'])
    expected=set(resolver.make_blocks(sites,resolver.graph_entries(graph),graph['edges']))
    emitted={int(v,16)for v in re.findall(rb'CASTAWAY_ENTRY\(([0-9A-Fa-f]+)\)',(ROOT/'generated/castaway-resolver/entries.inc').read_bytes())}
    assert expected==emitted,'Canonical CPS output does not match verified graph/supplement'
    protected=lambda pc:image.code(pc)and not(image.text[0]<=pc<image.text[1])
    # A verified CPS instruction can intentionally overlap the native C
    # decoder's instruction stream. Requalify those exact source boundaries.
    overlaps=[r for r in audit['excluded_sources']if int(r['source'],16)in sites]
    candidates=audit['thunks']+overlaps
    absent=[r for r in candidates if protected(int(r['target'],16))and int(r['target'],16)not in emitted]
    required=[r for r in absent if int(r['source'],16)in sites]
    cold=[r for r in absent if int(r['source'],16)not in sites]
    result=dict(known_cps_sites=len(sites),dispatch_entries=len(emitted),
                verified_overlap_contexts=len(overlaps),
                missing_verified_source_targets=len({r['target']for r in required}),
                bounded_cold_catalog_only_targets=len({r['target']for r in cold}),
                missing=required,cold_frontier=cold)
    write_json(args.output,result)
    print('CS CPS:',len(sites),'verified sites;',len(emitted),'entries;',result['missing_verified_source_targets'],'missing verified-source targets;',result['bounded_cold_catalog_only_targets'],'cold catalog-only targets')
    raise SystemExit(int(bool(required or args.strict and cold)))

if __name__=='__main__':main()
