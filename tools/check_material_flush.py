"""Material flush instead of the eager rebuild, and the Stories jump resolver.
1. The original executables: the manager's slots, that flush and rebuild clear the same
   caches, that the lookup, the frame queue and the rebuild share one builder, and the
   two places the log line counts.
   In all four: the lookup's third argument alone decides about queueing a material's neighbours.
2. The real material_flush.c on fake managers: which requests are redirected, stack and registers.
3. The real resolver of core.c and *_ret_jump against the plain definition, random targets."""
from pathlib import Path
import re, struct, subprocess, tempfile
import capstone
import zig_build
root = Path(__file__).resolve().parents[1]
host = root / 'android/host'
text = (host / 'material_flush.c').read_text(encoding='utf-8')
bindings = {e: [int(x, 16) for x in v] for e, *v in re.findall(
    r'\[S2_EDITION_(BASE|CS|PS|LS)\]=\{0x([0-9A-F]{8}),0x([0-9A-F]{8}),0x([0-9A-F]{8}),0x([0-9A-F]{2}),0x([0-9A-F]{2})\}', text)}
assert set(bindings) == {'BASE', 'CS', 'PS', 'LS'}
lookups = {e: int(v, 16) for e, v in re.findall(r'\[S2_EDITION_(BASE|CS|PS|LS)\]=0x([0-9A-F]{8}),', text)}
assert set(lookups) == {'BASE', 'CS', 'PS', 'LS'}
decoder = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_32)
for name, (vtable, rebuild, flush, definitions, entries) in bindings.items():
    data = (root / f'original/{"Sims2EP9" if name == "BASE" else "Sims" + name}.exe').read_bytes()
    pe, = struct.unpack_from('<I', data, 60)
    count, = struct.unpack_from('<H', data, pe + 6)
    table = pe + 24 + struct.unpack_from('<H', data, pe + 20)[0]
    base, = struct.unpack_from('<I', data, pe + 52)
    sections = [struct.unpack_from('<III', data, table + 40 * i + 12) for i in range(count)]
    def offset(va):
        return next(p + va - base - a for a, size, p in sections if a <= va - base < a + size)
    def slot(n): return struct.unpack_from('<I', data, offset(vtable + n))[0]
    def walk(va):
        """Direct calls, the return size and the moves of one function, following its branches."""
        todo, seen, calls, pops, moves = [va], set(), [], set(), {}
        while todo:
            at = todo.pop()
            for i in decoder.disasm(data[offset(at):offset(at) + 6000], at):
                if i.address in seen: break
                seen.add(i.address)
                op = i.op_str
                if i.mnemonic == 'call' and op.startswith('0x'): calls.append(int(op, 16))
                if i.mnemonic.startswith('j') and op.startswith('0x'): todo.append(int(op, 16))
                if i.mnemonic == 'mov': moves[i.address] = op
                if i.mnemonic == 'ret': pops.add(int(op or '0', 0))
                if i.mnemonic in ('jmp', 'ret', 'int3'): break
        return calls, pops, [moves[at] for at in sorted(moves)]
    assert slot(0x60) == rebuild and slot(0x64) == flush
    for va in (rebuild, flush):
        assert data.count(struct.pack('<I', va)) == 1, 'another data reference'
        assert walk(va)[1] == {8}, 'both take two arguments'
    lookup, queue = walk(slot(0x58))[0], walk(slot(0x44))[0]
    each = [c for c in walk(rebuild)[0] if walk(rebuild)[0].count(c) == 2 and set(walk(c)[0]) & set(lookup) & set(queue)]
    each = set(each)
    assert len(each) == 1, each
    calls, _, moves = walk(each.pop())
    builder = set(calls) & set(lookup) & set(queue)
    assert len(builder) == 1, 'one builder for lookup, queue and rebuild'
    assert set(calls) & set(walk(flush)[0]), 'the same cache clear'
    first = lambda moves, pattern: next(m for m in (re.fullmatch(pattern, x) for x in moves) if m)
    assert int(first(moves, r'e.., dword ptr \[(?!e[sb]p)e.. \+ (0x\w+)\]')[1], 16) == entries, 'the walk reads the number of entries first'
    moves = walk(slot(0x58))[2]
    item = first(moves, r'e.., dword ptr \[(e..) \+ e..\*4\]')
    vector = first(moves[:moves.index(item[0])][::-1], item[1] + r', dword ptr \[e.. \+ (0x\w+)\]')
    assert int(vector[1], 16) == definitions, 'the lookup takes the definition from this vector'
    # The lookup: 14h bytes of arguments; right after the builder it tests the low byte of the third one.
    assert slot(0x58) == lookups[name] and 0x14 in walk(lookups[name])[1]
    code = list(decoder.disasm(data[offset(lookups[name]):offset(lookups[name]) + 0x100], lookups[name]))
    build = next(k for k, i in enumerate(code) if i.mnemonic == 'call' and i.op_str.startswith('0x') and
                 int(i.op_str, 16) in walk(slot(0x44))[0] and [j.op_str for j in code[k - 4:k] if j.mnemonic == 'push'][:1] == ['1'])
    third = {'BASE': ('cmp byte ptr [ebp + 0x10], 0', 'je'), 'CS': ('mov al, byte ptr [esp + 0x60]', 'test al, al')}
    after = [f'{i.mnemonic} {i.op_str}' for i in code[build + 1:build + 3]]
    assert after[0] == third.get(name, third['CS'])[0] and after[1].startswith(third.get(name, third['CS'])[1]), after
    print(f'PASS {name}: slots, sole references, one builder {builder.pop():08X}, shared clear, layout, third argument of the lookup')

for name in ('main.c', 'petstories_main.c', 'lifestories_main.c'):
    code = re.sub(r'/\*.*?\*/|//[^\n]*', '', (host / name).read_text(encoding='utf-8'), flags=re.S)
    code = code.replace('void s2_material_flush_init(void);', '')
    assert code.count('s2_material_flush_init();') == 1, name + ': the hook is not installed'
    assert code.index('void_modules_init(') < code.index('s2_material_flush_init();'), name + ': installed too early'

def body(source, start, end):
    a = source.index(start)
    return source[a:source.index(end, a)]
core = (host / 'core.c').read_text(encoding='utf-8')
dispatch = body(core, 'typedef struct { uint32_t va; void_fn fn; } slot_t;', 'void void_dispatch_image(')
dispatch += body(core, 'static int in_image', 'void void_dispatch_init')
dispatch += body(core, '#define MAX_THUNKS', '/* x86 recomp_lookup')
dispatch += body(core, "static __attribute__((noinline)) recomp_func_t resolve_uncached", '/* ---------------------------------------------------------------- traps */')
control = (host / 'petstories_control.c').read_text(encoding='utf-8')
assert control.replace('petstories', 'lifestories').replace('PETSTORIES', 'LIFESTORIES').replace('/* PS', '/* LS') == \
    (host / 'lifestories_control.c').read_text(encoding='utf-8').replace('/* PS', '/* LS')
strip = lambda s: '\n'.join(l for l in s.splitlines() if not l.startswith('#include'))
source = r'''
#define _CRT_SECURE_NO_WARNINGS
#ifdef NDEBUG
#error this check is made of asserts
#endif
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef void (*void_fn)(void); typedef void (*recomp_func_t)(void);
static uint32_t mem[1<<20],g_esp,g_ecx,g_eax,g_cur_func,g_dispatch_gen;
#define MEM32(a) mem[((uint32_t)(a)&0x3FFFFFu)/4]
#define RECOMP_RETADDR 0xDEAD0000u
#define ICALL_TRACE_SIZE 128
#define GUEST_THUNK_BASE 0x7FF00000u
#define GUEST_THUNK_LIMIT 0x7FFF0000u
static uint32_t g_icall_trace[ICALL_TRACE_SIZE],g_icall_from[ICALL_TRACE_SIZE],recorded;
#define RECOMP_ICALL_RECORD(v) ((void)(v),++recorded)
static uint32_t image_lo[64],image_hi[64];static int image_count;
static int trace_n,wrapped;
static void void_fatal(const char *t,...){puts(t);abort();}
static void void_log(const char *t,...){(void)t;}
static unsigned unresolved;static uint32_t unresolved_va;
static void void_unresolved_target(uint32_t va){++unresolved;unresolved_va=va;}   /* the real one does not return */
static int count_thunks=-1;static uint32_t *thunk_calls;
static void_fn trace_wrap(uint32_t va,void_fn fn){(void)va;++wrapped;return fn;}
void void_dispatch_add(uint32_t va, void_fn fn);
''' + dispatch + r'''
#define VOID_PETSTORIES
static void petstories_ret_jump_test(void);
''' + strip(control) + r'''
enum {S2_EDITION_BASE,S2_EDITION_CS,S2_EDITION_PS,S2_EDITION_LS};
typedef struct {unsigned id;} edition_t;static edition_t edition;
static edition_t *s2_edition(void){return &edition;}
static int readable=1;
static int void_vm_readable(uint32_t p,uint32_t n){return readable&&p&&n;}
''' + strip(text) + r'''
static unsigned ran[8];static uint32_t next_target;
#define F(i) static void f##i(void){++ran[i];if(next_target){uint32_t t=next_target;next_target=0;petstories_ret_jump(t);}}
F(0) F(1) F(2) F(3)
static void_fn fs[]={f0,f1,f2,f3};
static int hosted,after;
static void host_call(void){++hosted;MEM32(g_esp)=0xBAD0;g_esp+=4;}   /* the thunk pops and overwrites its frame */
static void continuation(void){assert(hosted);++after;}
static unsigned rebuilt,flushed;static uint32_t seen_sp,seen_cx;
static void rebuild(void){++rebuilt;seen_sp=g_esp;seen_cx=g_ecx;g_esp+=12;}
static void flush(void){++flushed;seen_sp=g_esp;seen_cx=g_ecx;g_esp+=12;}
static unsigned looked;static uint32_t seen_third;
static void lookup(void){++looked;seen_sp=g_esp;seen_cx=g_ecx;seen_third=MEM32(g_esp+12);g_esp+=24;}
static uint32_t rnd(void){static uint32_t s=2463534242u;s^=s<<13;s^=s>>17;s^=s<<5;return s;}
int main(void){
 enum{N=60000};static uint32_t va[N];static unsigned char want[N];
 for(int i=0;i<N;++i){va[i]=0x400000u+(uint32_t)i*0x21u;want[i]=(unsigned char)(rnd()&3);void_dispatch_add(va[i],fs[want[i]]);}
 uint32_t thunk=void_thunk(host_call,"host");void_dispatch_add(0x3000000u,continuation);
 for(int mode=0;mode<3;++mode){            /* plain, thunk counting, call tracing */
  if(mode==1){count_thunks=1;thunk_calls=calloc(MAX_THUNKS,4);}
  if(mode==2){count_thunks=0;trace_n=1;}
  memset(resolve_cache,0,sizeof resolve_cache);wrapped=0;
  /* VA 0 looks like an empty slot, the others are bound nowhere: each reaches the trap, every time. */
  static const uint32_t unknown[]={0,0x5000001u,0x7FFEFFF0u};
  for(int n=0;n<6;++n){unresolved=0;assert(!void_resolve(unknown[n%3])&&unresolved==1&&unresolved_va==unknown[n%3]);}
  unresolved=0;
  for(int n=0;n<600000;++n){
   int i=(int)(rnd()%N);if(n&3)i%=300;    /* a hot set and cache collisions */
   if(!(rnd()%50)){want[i]=(unsigned char)(rnd()&3);void_dispatch_add(va[i],fs[want[i]]);}
   uint32_t gen=g_dispatch_gen;
   assert(void_resolve(va[i])==fs[want[i]]&&void_resolve(va[i])==void_dispatch_find(va[i]));
   assert((g_dispatch_gen!=gen)==(mode!=0));   /* observers keep invalidating the inline caches */
   int j=(int)(rnd()%N);unsigned a=ran[want[i]],b=ran[want[j]],r=recorded;next_target=(n&7)?0:va[j];int chain=!!next_target;
   g_cur_func=rnd();petstories_ret_jump(va[i]);
   assert(ran[want[i]]==a+1+(chain&&want[i]==want[j])&&ran[want[j]]==b+chain+(want[i]==want[j]));
   assert(recorded==r+1+(unsigned)chain&&g_icall_trace[127]==(chain?va[j]:va[i])&&g_icall_from[127]==g_cur_func);
  }
  assert(!!wrapped==(mode==2)&&!unresolved);
  unsigned total=ran[0]+ran[1]+ran[2]+ran[3];petstories_ret_jump(RECOMP_RETADDR);assert(total==ran[0]+ran[1]+ran[2]+ran[3]);
  g_esp=0x1000;MEM32(g_esp)=0x3000000u;hosted=after=0;petstories_ret_jump(thunk);assert(hosted==1&&after==1&&g_esp==0x1004);
  g_esp=0x1000;MEM32(g_esp)=RECOMP_RETADDR;hosted=after=0;petstories_ret_jump(thunk);assert(hosted==1&&!after);
  if(mode==1)assert(thunk_calls[0]==2);
 }
 puts("PASS resolver and computed jumps: 1.8 million, rebinding, collisions, counting, tracing, host continuation");
 trace_n=0;
 for(unsigned e=0;e<4;++e){
  material_current=0;edition.id=e;const material_binding *b=&material_bindings[e];
  material_lookup=0;void_dispatch_add(material_lookups[e],lookup);
  void_dispatch_add(b->rebuild,rebuild);
  memset(mem,0,sizeof mem);
  void_dispatch_add(b->flush,flush);s2_material_flush_init();s2_material_flush_init();
  assert(material_rebuild==rebuild&&void_dispatch_find(b->rebuild)==material_rebuild_hook&&void_dispatch_find(b->flush)==flush);
  g_ecx=0x20000;g_esp=0x8000;MEM32(0x8000+12)=0xAABBCC01;MEM32(0x8000+8)=7;MEM32(0x8000+16)=9;looked=0;
  void_dispatch_find(material_lookups[e])();
  assert(looked==1&&seen_third==0xAABBCC00&&seen_sp==0x8000&&seen_cx==0x20000&&g_esp==0x8000+24&&MEM32(0x8000+8)==7&&MEM32(0x8000+16)==9);
  uint32_t o=0x20000,sp=0x8000;MEM32(o)=b->vtable;MEM32(b->vtable+0x60)=b->rebuild;MEM32(b->vtable+0x64)=b->flush;
  uint32_t list=e?0x14:0x10,used=e?0x2C:0x24;   /* spelled out here, not taken from the table under test */
  MEM32(o+list)=0x21000;MEM32(o+list+4)=0x2100C;MEM32(0x21000)=0x22000;MEM32(0x21008)=0x23000;MEM32(0x22000+used)=5;MEM32(0x23000+used)=7;
  uint32_t m=0,n=0;material_count(o,&m,&n);assert(m==2&&n==12);
  for(uint32_t flags=0;flags<2;++flags)for(int named=0;named<2;++named)for(int bad=0;bad<3;++bad){
   rebuilt=flushed=0;g_ecx=o;g_esp=sp;MEM32(sp)=RECOMP_RETADDR;MEM32(sp+4)=named?0x9000:0;MEM32(sp+8)=flags;
   MEM32(o)=bad==1?1:b->vtable;MEM32(b->vtable+0x64)=bad==2?1:b->flush;
   void_dispatch_find(b->rebuild)();
   int redirect=!named&&!bad;assert(flushed==(unsigned)redirect&&rebuilt==(unsigned)!redirect);
   assert(seen_sp==sp&&seen_cx==o&&g_esp==sp+12&&MEM32(sp+8)==flags);
  }
 }
 puts("PASS material flush: Legacy, CS, PS, LS; named and foreign managers keep the original rebuild; no neighbours queued");
 return 0;}
'''
with tempfile.TemporaryDirectory() as folder:
    c, exe = Path(folder) / 'flush.c', Path(folder) / 'flush.exe'
    c.write_text(source, encoding='utf-8')
    zig_build.run(['zig', 'cc', '-O1', '-w', '-fno-sanitize=undefined', str(c), '-o', str(exe)], check=True)
    subprocess.run([str(exe)], check=True)
