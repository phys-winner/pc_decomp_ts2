"""Default-OFF ARM32-only, provenance-gated production build-copy rebase.

No generated/, catalog or lifter edits. Symbol/label names remain stable.
The macro wrapper is constant-foldable and exactly invertible, including the
negative displacements used by the lifter. A fresh audit manifest is required.
The production builder verifies the joined certificate before using these transforms.
"""
from __future__ import annotations
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re

from ep9_rebase_lex import candidates, mask, FUNCTION, OLD_BASE, NEW_BASE, SIZE

ROOT=Path(__file__).resolve().parents[1]
OUT=Path(os.environ.get('RECOMP_REBASE_TRACK',str(ROOT/'build/gen114/rebase'))).resolve()
if not OUT.is_relative_to(ROOT/'build'):
    raise ValueError('RECOMP_REBASE_TRACK must be inside build/')
WRAPPER=re.compile(rb'\bS2_EP9_VA\((0[xX][0-9A-Fa-f]+[uUlL]*|[0-9]+[uUlL]*|\(-0[xX][0-9A-Fa-f]+[uUlL]*\))\)')


def enabled(abi):
    return abi=='arm32' and os.environ.get('RECOMP_EP9_REBASE')=='1'


def fingerprint(abi):
    if not enabled(abi): return []
    return ['RECOMP_EP9_REBASE=1',NEW_BASE,hashlib.sha256(Path(__file__).read_bytes()).hexdigest()]


@lru_cache(maxsize=1)
def proof():
    summary=json.loads((OUT/'audit-summary.json').read_bytes())
    assert summary['emitted_not_seen']==0 and summary['decode_errors']==0
    origins=json.loads((OUT/'literal-origins.json').read_bytes())
    constants=json.loads((OUT/'unchanged-constants.json').read_bytes())
    unknown=json.loads((OUT/'unexplained.json').read_bytes())
    assert not unknown, 'unexplained literals: run/finish the provenance proof first'
    ambiguous=json.loads((OUT/'ambiguous-origins.json').read_bytes())
    assert not ambiguous,'ambiguous operand roles'
    missing=json.loads((OUT/'missing-relocated-operands.json').read_bytes())
    assert all(r.get('explanation') for r in missing),'unexplained relocated operands without literals'
    return summary,origins,constants


def inverse(text):
    """Restore only provenance-tagged literals; ordinary 0x04... constants stay."""
    return WRAPPER.sub(lambda m:m[1],text)


def transform_original(text,source,abi='arm32',active=None):
    if active is None:active=enabled(abi)
    if not active or abi!='arm32':return text
    summary,origins,constants=proof()
    name=Path(source).name
    record=next(r for r in summary['files'] if r['file']==name)
    assert hashlib.sha256(text).hexdigest()==record['sha256'],'generated source changed after audit: '+name
    edits=origins[name]
    parts=[];cursor=0
    for edit in edits:
        a,b=edit['offset'],edit['offset']+edit['length']
        assert text[a:b].decode()==edit['spelling']
        parts.extend((text[cursor:a],b'S2_EP9_VA(',text[a:b],b')'));cursor=b
    parts.append(text[cursor:]);out=b''.join(parts)
    assert inverse(out)==text,'literal inversion failed'
    return out


def transform_build_copy(text,source,abi='arm32',active=None):
    """After existing builder transforms. Exact unchanged C statement keys
    preserve non-address operands, including duplicated flag capture tokens."""
    if active is None:active=enabled(abi)
    if not active or abi!='arm32':return text
    summary,origins,constants=proof()
    fixed={}
    for r in constants:
        # Excluding comments makes a CRLF/localization-only build copy stable.
        key=(r['owner'],int(r['value'],16),re.sub(rb'\s+',b'',mask(r['source'].encode())))
        fixed[key]=True
    definitions=list(FUNCTION.finditer(text))
    index=0
    edits=[]
    for a,b,value,spelling,representation in candidates(text):
        while index+1<len(definitions) and definitions[index+1].start()<a:index+=1
        owner=definitions[index][2].decode() if definitions and definitions[index].start()<a else None
        lo=text.rfind(b'\n',0,a)+1
        hi=text.find(b'\n',b)
        if hi<0:hi=len(text)
        clean=re.sub(rb'\s+',b'',mask(text[lo:hi]))
        if (owner,value,clean) in fixed:continue
        edits.append((a,b))
    parts=[];cursor=0
    for a,b in edits:
        parts.extend((text[cursor:a],b'S2_EP9_VA(',text[a:b],b')'));cursor=b
    parts.append(text[cursor:]);out=b''.join(parts)
    assert inverse(out)==text
    return out


def transform_dispatch(text,abi='arm32',active=None):
    if active is None:active=enabled(abi)
    if not active or abi!='arm32':return text
    # The host rejects a dispatch table that is not strictly sorted. EP9 moves
    # before IJL15, so rebasing its keys requires reordering the rows too.
    pattern=re.compile(rb'^([ \t]*\{)(0x[0-9A-Fa-f]+u)(, [A-Za-z0-9_]+\},\r?\n)',re.M)
    rows=list(pattern.finditer(text))
    assert rows
    changed=[]
    for r in rows:
        value=int(r[2][2:-1],16)
        address=NEW_BASE+(value-OLD_BASE) if OLD_BASE<=value<OLD_BASE+SIZE else value
        token=b'S2_EP9_VA('+r[2]+b')' if address!=value else r[2]
        changed.append((address,r[1]+token+r[3]))
    assert len({a for a,_ in changed})==len(rows)
    return text[:rows[0].start()]+b''.join(row for _,row in sorted(changed))+text[rows[-1].end():]

