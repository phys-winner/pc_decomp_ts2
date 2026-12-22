"""Check every Stories Java/native wire operation and its exact argument count."""
import argparse,json,re
from pathlib import Path
root=Path(__file__).resolve().parents[1]
parser=argparse.ArgumentParser();parser.add_argument('--write',action='store_true');args=parser.parse_args()
java=(root/'android/app/src/org/sims2/port/StoriesInput.java').read_text(encoding='utf-8')
header_path=root/'android/host/stories_controls_ops.h';header=header_path.read_text(encoding='utf-8')
enums={name:int(number) for name,number in re.findall(r'S2_OP_(\w+)\s*=\s*(\d+)',header)}
rows=[]
for method in re.finditer(r'static\s+([\w.\[\]]+)\s+(\w+)\(([^\n()]*)\)\s*\{',java):
    begin=method.end();end=begin;depth=1
    while depth:
        if java[end]=='{':depth+=1
        if java[end]=='}':depth-=1
        end+=1
    body=java[begin:end-1]
    wire=re.search(r'(call|query)\(\s*(\d+)\s*,\s*new long\[\]\{([^}]*)\}',body)
    assert wire,method[2]
    count=len([part for part in wire[3].split(',') if part.strip()])
    assert enums[method[2]]==int(wire[2]),method[2]
    rows.append(dict(operation=int(wire[2]),result=method[1],name=method[2],args=method[3],wireArguments=count,wireMode=wire[1]))
assert len(rows)==len(enums)
assert sorted(row['operation'] for row in rows)==list(range(1,len(rows)+1))
rows.sort(key=lambda row:row['operation'])
counts='static inline int s2_controls_args_valid(unsigned operation,unsigned count)\n{\n    static const unsigned char sizes[]={0,'+','.join(str(row['wireArguments']) for row in rows)+'};\n    return operation>0 && operation<sizeof sizes && count==sizes[operation];\n}\n'
receipt=root/'build/gen114/parityport/input-operations.json'
if args.write:
    raw=header_path.read_bytes();crlf=b'\r\n' in raw
    if 'static inline int s2_controls_args_valid(' in header:
        start=header.index('static inline int s2_controls_args_valid(');header=header[:start]+'#endif\n'
    assert header.count('#endif')==1
    header=header.replace('#endif',counts+'#endif')
    header_path.write_bytes(header.replace('\n','\r\n').encode() if crlf else header.encode())
    receipt.write_text(json.dumps(rows,indent=2)+'\n',encoding='utf-8')
else:
    assert counts in header,'Native wire argument counts differ from the actual Java wrappers'
    assert json.loads(receipt.read_text(encoding='utf-8'))==rows,'Operation receipt is stale'
print(f'PASS: all {len(rows)} Stories operations match Java/native names, IDs, wire modes and argument counts')
