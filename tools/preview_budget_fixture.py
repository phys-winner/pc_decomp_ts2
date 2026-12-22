"""Insert the actual shared admission policy in existing single-thread queue fixtures."""
from pathlib import Path
def insert(source):
    root=Path(__file__).resolve().parents[1]
    policy=(root/'android/host/preview_budget.c').read_text(encoding='utf-8')
    policy=policy[policy.index('static _Atomic uint64_t'):policy.index('typedef struct {uint32_t update;')]
    # These older fixtures are single-threaded MSVC C; direct atomic accesses
    # have identical value semantics there. Production concurrency is retained.
    policy=policy.replace('_Atomic ','')
    boundary='static int void_input_active(void){return 0;}\nstatic uint64_t void_audio_pause_state(void){return 0;}\n'
    return source.replace('#include "preview_budget.h"',boundary+policy)
