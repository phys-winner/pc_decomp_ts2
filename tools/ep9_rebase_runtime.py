"""Stage certified ARM32 EP9 runtime copies without changing OFF inputs.

Used by the production builder only when RECOMP_EP9_REBASE=1 on ARM32.
It copies headers before changing them and records all input/output hashes.
"""
from __future__ import annotations
import hashlib
import json
from pathlib import Path
import re

from ep9_rebase_lex import candidates, COMMENTS

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build'


def sha(data):return hashlib.sha256(data).hexdigest()


def literals(text,*,pe=False):
    if pe:
        pinned=list(candidates(text))
        assert len(pinned)==1 and pinned[0][2]==0xA0000000,'PE host literals changed; review preferred-base exceptions'
        return text
    parts=[];cursor=0
    for a,b,value,spelling,representation in candidates(text):
        parts.extend((text[cursor:a],b'S2_EP9_VA(',text[a:b],b')'));cursor=b
    parts.append(text[cursor:]);return b''.join(parts)


def calls(text):
    """Find diagnostic call arguments without splitting nested C expressions."""
    tokens={m.start():m.end() for m in COMMENTS.finditer(text)}
    for match in re.finditer(rb'\b(void_log|void_fatal|VLOG|IOTRACE|CT_TRACE|snprintf)\s*\(',text):
        if any(a<=match.start()<b for a,b in tokens.items()):continue
        start=match.end();at=start;depth=1;arg=start;args=[]
        while at<len(text) and depth:
            if at in tokens:at=tokens[at];continue
            byte=text[at]
            if byte==40:depth+=1
            elif byte==41:
                depth-=1
                if not depth:args.append((arg,at));break
            elif byte==44 and depth==1:args.append((arg,at));arg=at+1
            at+=1
        if depth:raise ValueError('unterminated diagnostic call')
        yield match[1],args


FORMAT=re.compile(rb'%(?:[-+ #0]*)(?:[0-9]+|\*)?(?:\.(?:[0-9]+|\*))?([hljztL]*)([diuoxXfFeEgGaAcspn%])')
KNOWN_PC=re.compile(rb'\bg_cur_func\b|\bg_(?:enter_trace|icall_from|icall_trace)\s*\[|\btrace_va\s*\[|\bkey\.pc\s*\[|\bheld_(?:in|call|from)\b')
PLAIN_ADDRESS=re.compile(rb'^(?:pc|va|guest_va|caller|resume|handler|entry|address|from|target_va|encoder_va|lo|hi|base|image_base|slot|start|index_va|proc|c->wndproc|t->callback|s->key\.pc\[[012]\]|m->(?:base|entry)|f->resume)$')


def diagnostics(text):
    edits=[];sites=[]
    for name,args in calls(text):
        fmt_index=2 if name==b'snprintf' else 0
        if len(args)<=fmt_index:continue
        a,b=args[fmt_index]
        fmt=text[a:b].strip()
        strings=re.findall(rb'"((?:\\.|[^"\\])*)"',fmt)
        if not strings:continue
        fmt=b''.join(strings)
        arg=fmt_index+1
        for item in FORMAT.finditer(fmt):
            if item[2]==b'%':continue
            arg+=item[0].count(b'*')
            if arg>=len(args):break
            a,b=args[arg];expr=text[a:b].strip();arg+=1
            if item[2] not in (b'x',b'X') or item[1] in (b'll',b'j'):continue
            if b's2_ep9_original_va(' in expr:continue
            special=((b'UnhandledExceptionFilter:' in fmt and expr==b'record ? MEM32(record + 12) : 0') or
                     (b'atlas missed site=' in fmt and expr==b'MEM32(sp)') or
                     (fmt.startswith(b'D denied ') and expr==b'void_vm_readable(g_esp, 4) ? MEM32(g_esp) : 0') or
                     (b'[script] memdump ' in fmt and expr==b'from + i * 4u') or
                     (b'TLS callbacks are not run' in fmt and expr==b'MEM32(callbacks)') or
                     (b'[eh]' in fmt and (expr==b'info' or (b"'$' at" in fmt and expr==b'at'))))
            if special or KNOWN_PC.search(expr) or PLAIN_ADDRESS.fullmatch(expr) or b'S2_EP9_VA(' in expr:
                before=len(text[a:b])-len(text[a:b].lstrip())
                after=len(text[a:b])-len(text[a:b].rstrip())
                left,right=a+before,b-after
                edits.append((left,right,b's2_ep9_original_va((uint32_t)('+expr+b'))'))
                sites.append(dict(line=text.count(b'\n',0,left)+1,call=name.decode(),expression=expr.decode()))
    for a,b,replacement in sorted(set(edits),reverse=True):text=text[:a]+replacement+text[b:]
    return text,sites


def pe_source(text):
    text=text.decode('utf-8').replace('\r\n','\n')
    anchor='    uint32_t tail = spec->mapped_file_tail_bytes, mapped_size = image_size;'
    assert text.count(anchor)==1
    text=text.replace(anchor,'    if (image_base == 0xA0000000u) image_base = 0x04000000u;\n'+anchor)
    anchor='    free(file);\n    m->base = image_base;'
    assert text.count(anchor)==1
    text=text.replace(anchor,
        '    if (image_base == 0x04000000u) {\n'
        '        uint32_t nt = MEM32(image_base + 0x3Cu);\n'
        '        int error = s2_ep9_apply_highlow(GPTR(image_base), image_size,\n'
        '            MEM32(image_base + nt + 0xA0u), MEM32(image_base + nt + 0xA4u), 0x64000000u);\n'
        '        if (error) {\n'
        '            void_log("[void] EP9 HIGHLOW relocation rejected (error %d)", error);\n'
        '            free(file); return 0;\n'
        '        }\n'
        '    }\n'+anchor)
    text=text.replace('#include "host.h"','#include "host.h"\n#include "../runtime/ep9_reloc.h"',1)
    text=text.replace('uint32_t slot = (uint32_t)strtoul(iat, NULL, 16), target = MEM32(slot);',
                      'uint32_t slot = s2_ep9_guest_va((uint32_t)strtoul(iat, NULL, 16)), target = MEM32(slot);')
    return text.encode()


def memory_source(text):
    text=text.decode('utf-8').replace('\r\n','\n')
    pattern=r'    /\* The original image\'s entire allocation granules.*?\n    if \(\(uint32_t\)fault - S2_ARM32_IMAGE_BASE <\n        \(\(S2_ARM32_IMAGE_SIZE \+ 0xFFFFu\) & ~0xFFFFu\)\) return 0;'
    text,n=re.subn(pattern,'    /* The rebased EP9 image has ordinary identity fault addresses. */',text,flags=re.S)
    assert n==1,'image fault exclusion changed'
    text=text.replace('s2_arm32_image_delta = window - S2_ARM32_IMAGE_BASE;',
        'if (s2_arm32_image_delta != 0 || window != S2_ARM32_IMAGE_BASE) {\n'
        '            void_log("[void] EP9 identity startup requires zero image delta and the exact fixed range");\n'
        '            return 0;\n        }\n        s2_arm32_image_delta = 0;')
    text=text.replace('arm32 image window reservation failed: %s',
        'EP9 identity range 04000000..0520F000 unavailable; translated fallback disabled: %s')
    old='''        void_log("[void] arm32 image window: guest %08X+%08X -> host %08X",
                 S2_ARM32_IMAGE_BASE, S2_ARM32_IMAGE_SIZE, window);'''
    assert text.count(old)==1
    text=text.replace(old,'        void_log("[void] EP9 identity mapping: guest 04000000+0120F000, host 04000000, delta 00000000");')
    return text.encode()





FIXED_RESERVE='''static uint32_t s2_arm32_window_reserve(void)
{
    FILE *maps = fopen("/proc/self/maps", "re");
    if (!maps) return 0;
    char line[768]; unsigned long long start,end;
    while (fgets(line,sizeof line,maps)) {
        char perms[8];
        if (sscanf(line,"%llx-%llx %7s",&start,&end,perms)==3 &&
            !strncmp(perms,"---",3) && strstr(line,"[anon:" S2_ARM32_WINDOW_NAME "]") &&
            s2_arm32_window_valid(start,end)) {
            fclose(maps); return (uint32_t)start;
        }
    }
    fclose(maps);
    return s2_arm32_window_try(S2_ARM32_IMAGE_BASE);
}
'''


def stage(destination,active=True,abi='arm32'):
    active=bool(active and abi=='arm32')
    destination=Path(destination).resolve()
    assert destination.is_relative_to(OUT.resolve()) and destination!=OUT.resolve()
    rows=[];log_sites=[]
    paths=[]
    for tree in ('android/runtime','android/host'):
        paths.extend(p for p in (ROOT/tree).iterdir() if p.suffix in ('.h','.inc','.c'))
    # Preserve quoted relative includes used by actual host TUs. These are
    # frozen byte-for-byte, never transformed (in particular CPS integer IDs).
    for tree in ('android/render','android/texconv','android/support','reference/mojoshader'):
        paths.extend((ROOT/tree).rglob('*.h'))
    paths.extend((ROOT/'generated/castaway-resolver').glob('*.inc'))
    paths.extend((ROOT/'android/launcher/native').rglob('*.h'))
    paths.append(ROOT/'reference/dlmalloc/doc/dlalloc-2.8.6/malloc.c')
    for path in sorted(set(paths)):
        relative=path.relative_to(ROOT);target=destination/relative
        before=path.read_bytes();data=before
        if active and str(relative).replace('\\','/').startswith(('android/runtime','android/host')):
            if path.name=='arm32_image.h':data=(ROOT/'android/runtime/ep9_rebase/image.h').read_bytes()
            elif path.name=='arm32_image_window.h':
                source=data.decode().replace('\r\n','\n')
                # The guest allocator marks full 64 KiB granules mapped. The
                # final 4 KiB must also be our inaccessible early reservation.
                source=source.replace('S2_ARM32_IMAGE_SIZE','S2_ARM32_IMAGE_RESERVE_SIZE')
                source,n=re.subn(r'static int s2_arm32_window_valid\(.*?\n\}',
                    'static int s2_arm32_window_valid(uint64_t start,uint64_t end)\n{\n    return start == S2_ARM32_IMAGE_BASE && end == start + S2_ARM32_IMAGE_RESERVE_SIZE;\n}',source,flags=re.S)
                assert n==1
                source,n=re.subn(r'static uint32_t s2_arm32_window_reserve\(void\).*?\n\}',FIXED_RESERVE.rstrip(),source,flags=re.S)
                assert n==1;data=source.encode()
            elif path.name=='recomp_types.h':
                data=data.replace(b'#include <math.h>',b'#include <math.h>\n#include "ep9_rebase.h"',1)
                old=b'#if defined(RECOMP_DENSITY) && RECOMP_DENSITY && (defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES))'
                assert data.count(old)==1
                data=data.replace(old,b'#if defined(RECOMP_EP9_REBASE) || (defined(RECOMP_DENSITY) && RECOMP_DENSITY && (defined(VOID_PETSTORIES) || defined(VOID_LIFESTORIES)))')
            elif str(relative).replace('\\','/').startswith('android/host/'):
                data=literals(data,pe=path.name=='pe.c')
                if path.name=='host.h':
                    # The normal builder's earlier -Iandroid/runtime must not
                    # choose an original header for a staged host source.
                    data=data.replace(b'#include "recomp_types.h"',b'#include "../runtime/recomp_types.h"',1)
                elif path.name=='sims2_base_window.c':
                    # This binding TU intentionally includes only the small
                    # window-search declaration header before its initializer.
                    data=b'#include "../runtime/ep9_rebase.h"\n'+data
                elif path.name=='pe.c':data=pe_source(data)
                elif path.name=='memory.c':data=memory_source(data)
                elif path.name=='core.c':
                    data=data.replace(b'uint32_t v = (uint32_t)strtoul(env, &end, 16);',
                                      b'uint32_t v = s2_ep9_guest_va((uint32_t)strtoul(env, &end, 16));')
                elif path.name=='script.c':
                    data=data.replace(b'e->a = (int)(uint32_t)address;',
                                      b'e->a = (int)s2_ep9_guest_va((uint32_t)address);')
                # Preserve source-local RECOMP_* definitions before the first
                # runtime include; a compiler -include would run too early.
                data=data.replace(b'#include "recomp_types.h"',b'#include "../runtime/recomp_types.h"')
                data,sites=diagnostics(data)
                log_sites.extend(dict(file=relative.as_posix(),**r) for r in sites)
            else:
                assert not list(candidates(data)),'new unaudited runtime EP9 literal: '+str(relative)
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
        rows.append(dict(file=relative.as_posix(),input_sha256=sha(before),output_sha256=sha(data),changed=before!=data))
    if active:
        for name in ('ep9_rebase.h','ep9_reloc.h'):
            (destination/'android/runtime'/name).write_bytes((ROOT/'android/runtime/ep9_rebase'/('addresses.h' if name=='ep9_rebase.h' else 'relocate.h')).read_bytes())
    result=dict(active=active,rows=rows,diagnostic_sites=log_sites)
    (destination/'runtime-freeze.json').write_text(json.dumps(result,indent=2)+'\n',encoding='utf-8')
    print('runtime stage',active,len(rows),'files',sum(r['changed'] for r in rows),'changed',len(log_sites),'canonical diagnostic arguments',flush=True)
    return result

