"""Compile and execute real lifted bodies on this PC, with adversarial callees.

No phone, engine, or generated-source writes. Bounded scratch guest arena maps
arbitrary 32-bit addresses by low bits; all state/memory and every executed sync
are compared exactly. This tests the transform, not x86 instruction semantics.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor, ProcessPoolExecutor
import json
import hashlib
from pathlib import Path
import random
import re
import shutil
import subprocess
import time

import build_android as B
import register_sync as R
from check_register_sync import fixture

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'build/gen153/perf/regsync2/pc'
EDITIONS = {
    'legacy': ('generated/sims2-x86', 'build/pgo/hot-functions.txt'),
    'castaway': ('generated/castaway-x86', 'build/pgo/castaway.hot.txt'),
    'petstories': ('generated/petstories/petstories-x86', 'build/pgo/petstories.hot.txt'),
    'lifestories': ('generated/lifestories/lifestories-x86', 'build/pgo/lifestories.hot.txt'),
}

SUPPORT = {'legacy': ('generated/ijl15-x86',), 'castaway': ('generated/ijl15-x86',),
           'lifestories': ('generated/lifestories/ijl15-x86',)}

HEADER = r'''
#define VOID_DESKTOP_TEST 1
#define __linux__ 1
#define RECOMP_GENERATED_CODE 1
#define RECOMP_LOCAL_REGS 1
#define RECOMP_PLAIN_MEMORY 1
#include "recomp_types.h"
#undef _setjmp
#define _setjmp(jb, ...) __intrinsic_setjmpex((jb), __builtin_frame_address(0))
extern unsigned char arena[];
uintptr_t test_addr(uint32_t);
void snapshot(unsigned,unsigned);
void test_step(unsigned);
void stub(void);
void test_memset32(void *,uint32_t,uint32_t);
void test_memset16(void *,uint16_t,uint32_t);
void *test_memset(void *,int,size_t);
void *test_memcpy(void *,const void *,size_t);
void *test_memmove(void *,const void *,size_t);
#define MEMSET32 test_memset32
#define MEMSET16 test_memset16
#define SNAP(kind) snapshot(__COUNTER__ - SYNC_BASE - 1, kind)
#undef ADDR
#define ADDR(va) test_addr((uint32_t)(va))
static inline xmm_t test_xmm_ld(uint32_t a){xmm_t v;memcpy(&v,(const void*)test_addr(a),16);return v;}
static inline void test_xmm_st(uint32_t a,xmm_t v){memcpy((void*)test_addr(a),&v,16);}
#define xmm_ld test_xmm_ld
#define xmm_st test_xmm_st
#define memset test_memset
#define memcpy test_memcpy
#define memmove test_memmove
#undef RECOMP_FLAGS_OUT
#undef RECOMP_FLAGS_IN
#define RECOMP_FLAGS_OUT() (g_flag_k = _flag_k, g_flag_a = _flag_a, g_flag_b = _flag_b, g_flag_cf = _cf, SNAP(1))
#define RECOMP_FLAGS_IN() (_flag_k = g_flag_k, _flag_a = g_flag_a, _flag_b = g_flag_b, _cf = g_flag_cf, SNAP(2))
'''

RUNTIME = r'''
#undef memset
#undef memcpy
#undef memmove
#include <setjmp.h>
#include <signal.h>
#include <windows.h>
unsigned char arena[65536+65536], initial_arena[sizeof arena], saved_arena[sizeof arena];
recomp_machine_t g_m;
x87_window_t g_x87;
int g_fp_bias;
uint16_t g_fpu_sw, g_fpu_tw;
unsigned g_fpu_top_bias;
uint16_t g_seg_cs,g_seg_ds,g_seg_es,g_seg_fs,g_seg_gs,g_seg_ss;
uint64_t g_mm[8]; uint32_t g_gs_base,g_es_base;
ptrdiff_t g_mem_base;
uint32_t g_icall_trace[128],g_icall_from[128],g_icall_trace_idx,g_icall_count;
void (*recomp_yield_hook)(void);
static jmp_buf ended;
static unsigned steps, calls, records, seed, side;
static unsigned active_body, active_case, executed[20000], covered[20000];
static unsigned char visited[2][20000][2];
typedef struct {
    uint64_t mm[8];uint16_t segments[6],sw,tw;uint32_t gs_base,es_base;
    int fp_bias;unsigned top_bias,trace_index,trace_count,last_target,last_from;
    ptrdiff_t memory_base;
} extra_state;
static void capture_extra(extra_state *v){
    memset(v,0,sizeof *v);memcpy(v->mm,g_mm,sizeof g_mm);
    v->segments[0]=g_seg_cs;v->segments[1]=g_seg_ds;v->segments[2]=g_seg_es;
    v->segments[3]=g_seg_fs;v->segments[4]=g_seg_gs;v->segments[5]=g_seg_ss;
    v->sw=g_fpu_sw;v->tw=g_fpu_tw;v->gs_base=g_gs_base;v->es_base=g_es_base;
    v->fp_bias=g_fp_bias;v->top_bias=g_fpu_top_bias;v->memory_base=g_mem_base;
    v->trace_index=g_icall_trace_idx;v->trace_count=g_icall_count;
    if(g_icall_trace_idx){unsigned at=(g_icall_trace_idx-1)&127;v->last_target=g_icall_trace[at];v->last_from=g_icall_from[at];}
}
typedef struct { unsigned line,kind; recomp_machine_t m; extra_state extra; } event;
static event events[4096];
static uint32_t rnd(void){seed^=seed<<13;seed^=seed>>17;seed^=seed<<5;return seed;}
void test_step(unsigned line){(void)line;if(++steps>2000)longjmp(ended,3);}
uintptr_t test_addr(uint32_t a){test_step(0);return (uintptr_t)(arena+(a&65535));}
/* Guest bulk operations must never reach the harness or its event log.
 * Invalid spans end a case BEFORE any write; ordinary host-local vector copies
 * retain libc behavior. Overlapping memcpy inputs are undefined C: end them. */
static void checked_span(const void *p,size_t n){
    test_step(0);
    uintptr_t at=(uintptr_t)p,lo=(uintptr_t)arena,hi=lo+sizeof arena;
    if(n>sizeof arena || (at>=lo && at<=hi && n>hi-at))longjmp(ended,5);
}
int void_lift32_span(uintptr_t memory,unsigned bytes,unsigned write,uint32_t pc){
    (void)write;(void)pc;uintptr_t lo=(uintptr_t)arena,hi=lo+sizeof arena;
    if(memory<lo || memory>hi || bytes>hi-memory)longjmp(ended,5);
    test_step(0);return 1;
}
void *test_memset(void *p,int c,size_t n){checked_span(p,n);return memset(p,c,n);}
void *test_memmove(void *p,const void *q,size_t n){checked_span(p,n);checked_span(q,n);return memmove(p,q,n);}
void *test_memcpy(void *p,const void *q,size_t n){
    checked_span(p,n);checked_span(q,n);if(p==q)return p;
    uintptr_t a=(uintptr_t)p,b=(uintptr_t)q;
    if((a>b?a-b:b-a)<n)longjmp(ended,5);
    return memcpy(p,q,n);
}
void test_memset32(void *dst,uint32_t value,uint32_t count){
    unsigned char *p=dst;
    for(uint32_t i=0;i<count;i++,p+=4){test_step(0);if(p<arena||p>arena+sizeof arena-4)longjmp(ended,5);memcpy(p,&value,4);}
}
void test_memset16(void *dst,uint16_t value,uint32_t count){
    unsigned char *p=dst;
    for(uint32_t i=0;i<count;i++,p+=2){test_step(0);if(p<arena||p>arena+sizeof arena-2)longjmp(ended,5);memcpy(p,&value,2);}
}
void snapshot(unsigned line,unsigned kind){
    if(line<20000 && kind<=2) visited[side][line][kind-1]=1;
    if(records>=4096)longjmp(ended,3);
    event e;memset(&e,0,sizeof e);e.line=line;e.kind=kind;e.m=g_m;capture_extra(&e.extra);
    if(!side)events[records]=e;
    else if(memcmp(&events[records],&e,sizeof e)){
        printf("MISMATCH body=%u record=%u line=%u kind=%u\n",active_body,records,line,kind);
        const unsigned char *a=(const unsigned char*)&events[records].m,*b=(const unsigned char*)&e.m;
        for(unsigned j=0;j<sizeof e.m;j++)if(a[j]!=b[j]){printf("byte=%u before=%02x after=%02x\n",j,a[j],b[j]);break;}
        exit(7);
    }
    records++;
}
void stub(void){
    snapshot(0,9);calls++;
    uint32_t *p=&g_m.m_eax;for(unsigned i=0;i<8;i++){uint32_t v=rnd();p[i]=(active_case%6==0)?1:((active_case%6==1)?0:((active_case%6==2)?~0u:v));}
    g_m.m_flag_k=rnd()%8;g_m.m_flag_a=rnd();g_m.m_flag_b=rnd();g_m.m_flag_cf=rnd();
    for(unsigned i=0;i<8;i++)for(unsigned j=0;j<4;j++)g_m.m_xmm[i].u32[j]=rnd();
    g_m.m_stp=g_x87.v+X87_CENTRE+(rnd()%5)-2;
    for(unsigned i=0;i<8;i++)g_m.m_stp[i]=(int32_t)rnd()/65536.;
    unsigned at=rnd()&65535;arena[at]=(unsigned char)rnd();
}
recomp_func_t void_resolve(uint32_t va){(void)va;return stub;}
void void_lift_trap(uint32_t pc,const char *s){(void)pc;(void)s;longjmp(ended,4);}
uint64_t void_rdtsc(void){return rnd();}
void void_cpuid(uint32_t a,uint32_t b){(void)a;(void)b;stub();}
void (void_fpu_remainder)(uint32_t a,int b){(void)a;(void)b;stub();}
void recomp_eh_push(recomp_ehframe_t *f){(void)f;}
void recomp_eh_pop(recomp_ehframe_t *f){(void)f;}
static LONG CALLBACK fault(PEXCEPTION_POINTERS p){
    if(p->ExceptionRecord->ExceptionCode==EXCEPTION_ACCESS_VIOLATION ||
       p->ExceptionRecord->ExceptionCode==EXCEPTION_INT_DIVIDE_BY_ZERO ||
       p->ExceptionRecord->ExceptionCode==EXCEPTION_ILLEGAL_INSTRUCTION)longjmp(ended,5);
    return EXCEPTION_CONTINUE_SEARCH;
}
typedef void (*body_fn)(void);
typedef struct { body_fn before,after; const char *name; const unsigned *sites; } pair;
extern pair pairs[];
int main(int argc,char **argv){
    unsigned count=(unsigned)strtoul(argv[1],0,10),cases=(unsigned)strtoul(argv[2],0,10);
    AddVectoredExceptionHandler(1,fault);recomp_yield_hook=stub;
    unsigned with_call=0,total_records=0,coverage=0,total_sites=0,ended_cases=0;
    for(unsigned i=0;i<count;i++){
        active_body=i;memset(visited,0,sizeof visited);unsigned had_call=0;
        total_sites+=*pairs[i].sites;
        for(unsigned c=0;c<cases;c++){
            active_case=c;
            seed=0x9e3779b9u^(i*31337+c*7919);unsigned saved_seed=seed;
            recomp_machine_t initial;memset(&initial,0,sizeof initial);
            uint32_t *p=(uint32_t*)&initial;
            for(unsigned k=0;k<8;k++)p[k]=(c%6==0)?0:((c%6==1)?1:((c%6==2)?~0u:((c%6==3)?rnd()&255:rnd())));
            initial.m_esp=0x8000;initial.m_ebp=0x9000;initial.m_fpu_cw=0x27f;initial.m_mxcsr=0x1f80;
            initial.m_flag_k=rnd()%8;initial.m_flag_a=rnd();initial.m_flag_b=rnd();initial.m_flag_cf=rnd();
            initial.m_stp=g_x87.v+X87_CENTRE;
            for(unsigned k=0;k<8;k++)for(unsigned j=0;j<4;j++)initial.m_xmm[k].u32[j]=rnd();
            for(unsigned k=0;k<sizeof arena;k++)initial_arena[k]=(c%3==0)?0:(unsigned char)rnd();
            x87_window_t initial_x87;for(unsigned k=0;k<X87_WINDOW;k++){initial_x87.v[k]=(int32_t)rnd()/32768.;initial_x87.i[k]=(int32_t)rnd();}
            saved_seed=seed;unsigned nrecords=0,ncalls=0,nsteps=0;int status=0;
            recomp_machine_t final; x87_window_t final_x87;extra_state final_extra;
            for(side=0;side<2;side++){
                g_m=initial;g_x87=initial_x87;g_fp_bias=0;g_fpu_sw=g_fpu_tw=0;g_fpu_top_bias=0;
                memset(g_mm,0,sizeof g_mm);
                g_seg_cs=g_seg_ds=g_seg_es=g_seg_fs=g_seg_gs=g_seg_ss=0;
                g_gs_base=g_es_base=0;g_mem_base=0;
                memset(g_icall_trace,0,sizeof g_icall_trace);memset(g_icall_from,0,sizeof g_icall_from);
                g_icall_trace_idx=g_icall_count=0;seed=saved_seed;steps=calls=records=0;
                memcpy(arena,initial_arena,sizeof arena);
                int result=setjmp(ended);
                if(!result)(side?pairs[i].after:pairs[i].before)();
                extra_state actual_extra;capture_extra(&actual_extra);
                if(!side){memcpy(&final_extra,&actual_extra,sizeof final_extra);final=g_m;final_x87=g_x87;memcpy(saved_arena,arena,sizeof arena);nrecords=records;ncalls=calls;nsteps=steps;status=result;}
                else if(result!=status||records!=nrecords||calls!=ncalls||steps!=nsteps||memcmp(&g_m,&final,sizeof final)||memcmp(&g_x87,&final_x87,sizeof final_x87)||memcmp(arena,saved_arena,sizeof arena)||memcmp(&actual_extra,&final_extra,sizeof final_extra)){
                    printf("STATE DIFF machine=%d x87=%d memory=%d auxiliary=%d\n",memcmp(&g_m,&final,sizeof final),memcmp(&g_x87,&final_x87,sizeof final_x87),memcmp(arena,saved_arena,sizeof arena),memcmp(&actual_extra,&final_extra,sizeof final_extra));
                    printf("FINAL MISMATCH body=%u name=%s case=%u status=%d/%d records=%u/%u calls=%u/%u steps=%u/%u\n",i,pairs[i].name,c,status,result,nrecords,records,ncalls,calls,nsteps,steps);return 8;
                }
            }
            had_call|=ncalls!=0;total_records+=nrecords;ended_cases+=status!=0;
        }
        for(unsigned k=0;k<20000;k++)for(unsigned j=0;j<2;j++)coverage+=visited[0][k][j]!=0;
        with_call+=had_call;
    }
    printf("PASS bodies=%u cases=%u with_call=%u records=%u covered_sync=%u static_sync=%u ended_cases=%u\n",count,count*cases,with_call,total_records,coverage,total_sites,ended_cases);
#if RECOMP_REG_SYNC == 2
    if(recomp_reg_sync_failures){printf("CHECK FAILURES %llu\n",recomp_reg_sync_failures);return 9;}
#endif
    return 0;
}
'''


def instrument_header(data):
    # Body-local macros are the actual production transfers; append observers.
    return re.sub(r'(#define RECOMP_REGS_(OUT|IN)\(\) )\(([^\n]*)\)',
                  lambda m: m[1] + '(' + m[3] + ', SNAP(' + ('1' if m[2] == 'OUT' else '2') + '))', data)


def instrument_transfers(original):
    def transfer(mask, available, out, variant, function, line):
        parts = []
        # CALL originally has FLAGS_OUT then REGS_OUT. Observe both intermediate
        # states, including sites where the masked transfer becomes empty.
        for group in (R.FLAGS, R.REGS) if out else (R.REGS if available & R.REGS else R.FLAGS,):
            present = available & group
            if not present: continue
            parts += [original(mask & group, present, out, variant, function, line), f'SNAP({1 if out else 2})']
        if not parts:
            parts = [original(mask, available, out, variant, function, line), f'SNAP({1 if out else 2})']
        return '(' + ', '.join(parts) + ')'
    return transfer


def statement_forms(body):
    """Semicolon/brace-delimited C token shapes, retaining operators/helpers,
    widths and field types; normalize literals, addresses, GPRs and temporaries.
    Count forms in ALL hot bodies, including bodies refused by either verifier.
    """
    text = re.sub(r'/\*.*?\*/|//[^\n]*', '', body.decode() if isinstance(body, bytes) else body, flags=re.S)
    text = re.sub(r'"(?:\\.|[^"\\])*"', 'STRING', text)
    text = re.sub(r'\bsub_\w+|\bL_\w+|\b_ljump\b', 'TARGET', text)
    text = re.sub(r'\b(?:l_)?(?:eax|ecx|edx|ebx|esp|esi|edi|ebp)\b', 'REG', text)
    text = re.sub(r'\b_(?!xmm\b|flag_[kab]\b|cf\b|st\b|mm\b)[A-Za-z]\w*', 'TEMP', text)
    text = re.sub(r'\b(?:0x[0-9A-Fa-f]+|\d+(?:\.\d*)?(?:[eE][+-]?\d+)?)[uUlLfF]*\b', 'NUM', text)
    return {re.sub(r'\s+', '', part) for part in re.split(r'[;{}]', text) if part.strip()}


def scan_forms(task):
    filename, hot = task
    path=Path(filename); data=path.read_bytes(); rows=[]; representatives={}
    for name,a,b in R.bodies(data):
        if hot is not None and name not in hot: continue
        body=data[a:b]; key=len(rows)
        rows.append((name.decode(),a,b,b'RECOMP_CALL(' in body or b'RECOMP_ICALL(' in body))
        for form in statement_forms(body): representatives.setdefault(form,key)
    return path.resolve().as_posix(),hashlib.sha256(data).hexdigest(),rows,representatives


def select(edition, count, allow_unprofiled, hot_dir=None, workers=1, support_only=False):
    directory, listing = EDITIONS[edition]
    listing = ROOT / listing
    if hot_dir and (hot_dir / (edition + '.hot.txt')).is_file(): listing = hot_dir / (edition + '.hot.txt')
    hot_bytes = listing.read_bytes() if listing.is_file() else None
    hot = set(hot_bytes.split()) if hot_bytes is not None else None
    if hot is None and not allow_unprofiled:
        return [], {'edition': edition, 'missing_hot_list': str(listing.relative_to(ROOT))}
    # Workers retain offsets and one representative per form, rather than a
    # copy of every body and its repeated shape strings. Inputs are hash-bound.
    directories=list(SUPPORT.get(edition,()))
    if not support_only: directories.insert(0,directory)
    paths=[p for folder in directories for p in sorted((ROOT/folder).glob('*.c')) if p.name!='recomp_dispatch.c']
    rows=[]; representatives={}; source_hashes={}
    tasks=[(str(p),hot) for p in paths]
    pool=ProcessPoolExecutor(min(workers,4)) if workers>1 else None
    try:
        results=pool.map(scan_forms,tasks) if pool else map(scan_forms,tasks)
        for n,(filename,digest,entries,forms) in enumerate(results):
            base=len(rows); source_hashes[filename]=digest
            rows.extend((name,a,b,has_call,filename) for name,a,b,has_call in entries)
            for form,index in sorted(forms.items()): representatives.setdefault(form,base+index)
            if n%80==0: print('forms',edition,n,'/',len(paths),'bodies',len(rows),'forms',len(representatives),flush=True)
    finally:
        if pool: pool.shutdown()
    rng=random.Random(153); indices=list(range(len(rows))); rng.shuffle(indices)
    indices.sort(key=lambda i:not rows[i][3])
    chosen=set(indices[:count]); raw_bodies={}
    def load(wanted):
        grouped={}
        for i in wanted:
            if i not in raw_bodies: grouped.setdefault(rows[i][4],[]).append(i)
        for filename,items in sorted(grouped.items()):
            data=Path(filename).read_bytes()
            assert hashlib.sha256(data).hexdigest()==source_hashes[filename], 'Source changed during form census: '+filename
            for i in items: raw_bodies[i]=data[rows[i][1]:rows[i][2]]
    load(chosen); covered=set()
    for i in chosen: covered|=statement_forms(raw_bodies[i])
    for form in sorted(set(representatives)-covered): chosen.add(representatives[form])
    load(chosen)
    selected=[]
    for i in sorted(chosen):
        name,_,_,_,filename=rows[i]; data=B.localize_registers(raw_bodies[i])
        a=data.index(b'void '+name.encode()+b'(void) {'); available=R.available_from_header(data[:a])
        selected.append((name,data[:a].decode(),data[a:].decode(),available,filename))
        covered|=statement_forms(raw_bodies[i])
    assert covered==set(representatives)
    return selected, {'edition':edition,'profiled':hot is not None,'hot_list':str(listing),
                      'hot_sha256':hashlib.sha256(hot_bytes).hexdigest() if hot_bytes is not None else None,
                      'source_sha256':source_hashes,'selected':len(selected),'random_bodies':min(count,len(rows)),
                      'rare_shape_extra_bodies':len(chosen)-min(count,len(rows)),
                      'statement_forms_total':len(representatives),'statement_forms_covered':len(covered),
                      'statement_forms':sorted(representatives),'candidates':len(rows)}


def generate(rows, directory, variant='1', mutation=None):
    directory.mkdir(parents=True, exist_ok=True)
    original = R.transfers
    R.transfers = instrument_transfers(original)
    units, pairs, sites, refused = [], [], 0, []
    try:
        for batch in range(0, len(rows), 30):
            chunks = [HEADER, R.MACROS.decode()]
            for i, (name, header, body, available, source) in enumerate(rows[batch:batch+30], batch):
                if i % 300 == 0: print('rewriting', i, '/', len(rows), flush=True)
                before, after = f'before_{i}', f'after_{i}'
                try:
                    transformed, parsed, _ = R.rewrite(body, available, variant, name)
                except R.Refused as error:
                    transformed, parsed = body, None
                    refused.append({'function': name, 'reason': str(error)})
                if mutation:
                    # The positive controls modify the actual selected mask,
                    # not a separate implementation of the analysis.
                    def broken(mask, av, out, mode, function, line):
                        if (mutation == 'dirty' and out) or (mutation == 'live' and not out): mask &= ~R.BITS['eax']
                        return instrument_transfers(original)(mask, av, out, mode, function, line)
                    R.transfers = broken
                    verifier = R.verify_rewrite
                    try:
                        try: R.rewrite(body, available, variant, name)
                        except R.Refused as error:
                            assert str(error).startswith('verifier:'), error
                        else:
                            # This body may not need EAX; the other control does.
                            pass
                        R.verify_rewrite = lambda *args: None
                        transformed, parsed, _ = R.rewrite(body, available, variant, name)
                    finally:
                        R.verify_rewrite = verifier
                        R.transfers = instrument_transfers(original)
                sites += sum(n.kind in ('out', 'in') for n in parsed.nodes) if parsed else 0
                # All guest callees are opaque adversarial stubs. The body
                # itself is renamed after replacing callees, so recursion also
                # goes through a stub rather than another tested body.
                for code, symbol in ((body, before), (transformed, after)):
                    code = re.sub(r'\bsub_\w+\b', 'stub', code)
                    code = code.replace('void stub(void) {', f'void {symbol}(void) {{', 1)
                    code = re.sub(r'^(L_\w+:|_ljump:)', r'\1 test_step(__LINE__);', code, flags=re.M)
                    code = code.replace('RECOMP_ENTER(', '(test_step(__LINE__), RECOMP_ENTER(')
                    # Close the wrapper around the sole literal ENTER.
                    code = re.sub(r'(RECOMP_ENTER\([^;]+\));', r'\1);', code)
                    chunks += [f'enum {{base_{symbol} = __COUNTER__}};\n#undef SYNC_BASE\n#define SYNC_BASE base_{symbol}\n',
                               '#line 1 "lifted"\n', instrument_header(header), code,
                               f'const unsigned sites_{symbol} = __COUNTER__ - base_{symbol} - 1;\n']
                pairs += [f'{{{before},{after},"{name}",&sites_{before}}}']
            path = directory / f'batch_{batch//30:03}.c'
            path.write_text('\n'.join(chunks), encoding='utf-8'); units.append(path)
    finally:
        R.transfers = original
    units.append(write_main(rows, directory))
    return units, sites, refused


def write_main(rows, directory):
    main = HEADER + RUNTIME + '\n' + '\n'.join(f'void before_{i}(void); void after_{i}(void); extern const unsigned sites_before_{i};' for i in range(len(rows)))
    pairs=[f'{{before_{i},after_{i},"{row[0]}",&sites_before_{i}}}' for i,row in enumerate(rows)]
    main += '\npair pairs[] = {' + ',\n'.join(pairs) + '};\n'
    path = directory / 'main.c'; path.write_text(main, encoding='utf-8')
    return path


def compile_run(rows, directory, cases, variant='1', mutation=None, jobs=4, resume=False):
    stamp=directory/'emission.json'
    identity=R.fingerprint()
    row_hash=hashlib.sha256(json.dumps(rows,sort_keys=True).encode()).hexdigest()
    header_hash=hashlib.sha256(HEADER.encode()).hexdigest()
    if resume:
        if not stamp.is_file(): raise ValueError('Missing PC emission receipt; generate again')
        emission=json.loads(stamp.read_text(encoding='utf-8'))
        if (emission['fingerprint']!=identity or emission['rows_sha256']!=row_hash or
                emission['header_sha256']!=header_hash or emission['variant']!=variant or emission['mutation']!=mutation):
            raise ValueError('PC emission receipt differs; generate again')
        units=[]
        for name,digest in emission['batches'].items():
            path=directory/name
            if path.name!=name or hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
                raise ValueError('PC emitted source differs: '+name)
            units.append(path)
        units.append(write_main(rows,directory))
        sites,refused=emission['sites'],emission['refused']
    else:
        units,sites,refused=generate(rows,directory,variant,mutation)
        if identity!=R.fingerprint(): raise ValueError('Tool changed during PC emission')
        emission={'fingerprint':identity,'rows_sha256':row_hash,'header_sha256':header_hash,
                  'variant':variant,'mutation':mutation,'sites':sites,'refused':refused,
                  'batches':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in units if p.name!='main.c'}}
        stamp.write_text(json.dumps(emission,indent=1)+'\n',encoding='utf-8')
    cc = shutil.which('zig')
    assert cc, 'zig cc required on Windows'
    runtime_digest = b''.join(p.read_bytes() for p in sorted((ROOT / 'android/runtime').glob('*.h')))
    def one(path):
        obj = path.with_suffix('.o')
        command = [cc, 'cc', '-O1', '-w', '-fno-strict-aliasing', '-fwrapv', '-ffp-contract=off',
                   '-DRECOMP_REG_SYNC=' + str(('0', '1', 'check', 'poison').index(variant)), '-I' + str(ROOT / 'android/runtime'), '-c', str(path), '-o', str(obj)]
        key = hashlib.sha256(path.read_bytes() + runtime_digest + json.dumps(command).encode()).hexdigest()
        receipt = obj.with_suffix('.key')
        if obj.is_file() and receipt.is_file() and receipt.read_text(encoding='utf-8') == key: return obj
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True, timeout=300)
        if result.returncode: raise RuntimeError(path.name + '\n' + result.stderr[-3500:])
        receipt.write_text(key, encoding='utf-8')
        return obj
    with ThreadPoolExecutor(min(jobs, 8)) as executor: objects = list(executor.map(one, units))
    binary = directory / 'test.exe'
    rsp = directory / 'link.rsp'; rsp.write_text('\n'.join('"' + p.as_posix() + '"' for p in objects), encoding='utf-8')
    result = subprocess.run([cc, 'cc', '@' + str(rsp), '-o', str(binary)], capture_output=True, text=True, timeout=60)
    if result.returncode: raise RuntimeError(result.stderr[-3500:])
    result = subprocess.run([str(binary), str(len(rows)), str(cases)], capture_output=True, text=True, timeout=max(60,min(600,len(rows)*cases//100)))
    return {'returncode': result.returncode, 'stdout': result.stdout, 'stderr': result.stderr[-1500:], 'static_selected_sync_sites': sites, 'bodies': len(rows), 'full_body_fallbacks': refused}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--support-only', action='store_true', help='Qualify IJL15 support bodies separately')
    parser.add_argument('--hot-dir', type=Path, help='Explicit frozen profile-adjacent edition lists')
    parser.add_argument('--per-edition', type=int, default=750)
    parser.add_argument('--cases', type=int, default=6)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--allow-unprofiled', action='store_true', help='Supplement missing edition hot lists; report explicitly')
    parser.add_argument('--variant', choices=['1', 'check', 'poison'], default='1')
    parser.add_argument('--editions', nargs='+', default=list(EDITIONS))
    parser.add_argument('--controls-only', action='store_true')
    parser.add_argument('--resume-emission', action='store_true', help='Validate a pinned emission receipt, then relink/rerun its compiled C')
    parser.add_argument('--reuse-corpus', type=Path, help='Repeat a saved, explicitly frozen PC corpus')
    parser.add_argument('--name', help='Separate evidence/output directory for a corpus run')
    args = parser.parse_args(); OUT.mkdir(parents=True, exist_ok=True)
    started = time.time(); report = {'selection': [], 'variant': args.variant, 'seed': 153, 'transform_fingerprint': R.fingerprint()}
    rows = []
    if args.reuse_corpus:
        saved = json.loads(args.reuse_corpus.read_text(encoding='utf-8'))
        rows = saved['rows']; report['selection'] = saved['selection']
        report['corpus_sha256'] = hashlib.sha256(args.reuse_corpus.read_bytes()).hexdigest()
    if not args.controls_only:
        if not args.reuse_corpus:
            for edition in args.editions:
                selected, stat = select(edition, args.per_edition, args.allow_unprofiled, args.hot_dir, args.jobs, args.support_only)
                rows += selected; report['selection'].append(stat)
                print('selected', edition, len(selected), flush=True)
                (OUT/(('selected-support-' if args.support_only else 'selected-')+edition+'.json')).write_text(json.dumps({'selection':[stat],'rows':selected}),encoding='utf-8')
            corpus = OUT / (('corpus-support-' if args.support_only else 'corpus-') + str(args.per_edition) + '-' + '-'.join(args.editions) + '.json')
            corpus.write_text(json.dumps({'selection': report['selection'], 'rows': rows}), encoding='utf-8')
        if rows:
            report['differential'] = compile_run(rows, OUT / (args.name or args.variant), args.cases, args.variant, jobs=args.jobs, resume=args.resume_emission)
            print({k:v for k,v in report['differential'].items() if k != 'full_body_fallbacks'}, flush=True)
    controls = []
    for code in ('eax = 123; RECOMP_REGS_OUT(); return;', 'RECOMP_CALL(sub_2); RECOMP_FLAGS_IN(); MEM32(ebx) = eax; RECOMP_REGS_OUT(); return;'):
        data = B.localize_registers(fixture(code).encode()); a = data.index(b'void sub_1(')
        controls.append(('sub_1', data[:a].decode(), data[a:].decode(), R.available_from_header(data[:a]), 'control'))
    control_dir=OUT/('controls-'+(args.name or args.variant))
    regressions=[]
    final='RECOMP_FLAGS_OUT(); RECOMP_REGS_OUT(); return;'
    for code in (
        'RECOMP_CALL(sub_2); RECOMP_FLAGS_IN(); if (ecx == 0) goto L_zero;\n'
        'MEM32(ebx) = 7; ecx = 1; goto L_end;\nL_zero:\necx = 0;\nL_end:\n',
        'MEM32(ebx) = (ecx = 7);', 'eax += ecx, ebx = 7;',
        'eax = (ebx <<= 3);', 'eax = (ebx >>= 3);',
        'ecx ? eax++ : ebx++;', 'uint32_t t = _cf++;',
        'eax = (SET_LO8(ebx, ecx), 7);'):
        data=B.localize_registers(fixture(code+'\n'+final).encode()); a=data.index(b'void sub_1(')
        regressions.append(('sub_1',data[:a].decode(),data[a:].decode(),R.available_from_header(data[:a]),'parser-regression'))
    report['parser_regressions']=compile_run(regressions,control_dir/'parser-regressions',6,jobs=args.jobs)
    assert report['parser_regressions']['returncode']==0, report['parser_regressions']
    report['positive_controls'] = {}
    for mutation in ('dirty', 'live'):
        result = compile_run(controls, control_dir / mutation, 2, mutation=mutation, jobs=args.jobs)
        assert result['returncode'] in (7, 8), ('positive control not detected', mutation, result)
        report['positive_controls'][mutation] = result
    assert report['transform_fingerprint'] == R.fingerprint(), 'Tool changed during PC qualification'
    report['seconds'] = round(time.time() - started, 1)
    output = OUT / ('controls.json' if args.controls_only else (args.name or args.variant) + '.json')
    output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(output, 'seconds', report['seconds'])
    if report.get('differential', {}).get('returncode', 0): raise SystemExit(1)


if __name__ == '__main__': main()
