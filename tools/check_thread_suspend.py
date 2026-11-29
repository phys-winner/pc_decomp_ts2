"""Run production SuspendThread/ResumeThread and machine gates on Linux/WSL.

Includes the existing pthread machine/urgent-loan regression. No phone, game
data or copied implementation of the synchronization functions is needed.
"""
from pathlib import Path
import platform
import shutil
import subprocess

import check_machine_yield as machine

API = r'''
typedef struct { int kind; void *data; } void_object;
#define VOID_OBJ_THREAD 1
#define ERROR_INVALID_HANDLE_ 6u
#define WINAPI_EXPORT(dll,name,nargs) static uint32_t name##_impl(void)
static __thread uint32_t api_argument, api_error;
#define ARG(i) (api_argument)
enum { H_MAIN=100, H_WORKER=101 };
static void_object main_object={VOID_OBJ_THREAD,NULL}, worker_object={VOID_OBJ_THREAD,NULL};
static void_object *void_handle_get(uint32_t h, int kind) {
    void_object *o=h==H_MAIN ? &main_object : h==H_WORKER ? &worker_object : NULL;
    return o && o->kind==kind && o->data ? o : NULL;
}
static void_thread *void_thread_self(void) { assert(t_self); return t_self; }
static void void_set_last_error(uint32_t error) { api_error=error; }
'''

TEST = r'''
static _Atomic int suspend_step, allow_kernel_return;
static uint32_t suspend_handle(uint32_t handle) { api_argument=handle; return SuspendThread_impl(); }
static uint32_t resume_handle(uint32_t handle) { api_argument=handle; return ResumeThread_impl(); }
static void prepare_suspend_worker(unsigned initial_count) {
    t_self=&local; local.depth=0; local.id=0x204; local.regs=0x2468;
    local.suspended=initial_count; worker_object.data=&local;
    atomic_store(&suspend_step,1);
}
static void reset_suspend_case(void) {
    assert(atomic_load(&ticket_next)==atomic_load(&ticket_serving));
    assert(!any_parked() && !atomic_load(&machine_sleepers));
    t_self=&local; local.depth=0; local.suspended=0;
    main_object.data=&local; worker_object.data=NULL;
    atomic_store(&suspend_step,0); atomic_store(&allow_kernel_return,0);
}
static void await_step(int step) {
    while(atomic_load(&suspend_step)<step) sched_yield();
}
static void await_next_ticket(uint64_t next) {
    while(atomic_load(&ticket_next)<next) sched_yield();
}
static void finish_suspend_case(pthread_t worker, int final_step) {
    assert(!pthread_join(worker,NULL));
    assert(atomic_load(&suspend_step)==final_step);
    assert(atomic_load(&ticket_next)==atomic_load(&ticket_serving));
    assert(!any_parked() && !atomic_load(&machine_sleepers));
    worker_object.data=NULL;
}
static void *suspend_at_entry(void *initial) {
    prepare_suspend_worker((unsigned)(uintptr_t)initial);
    void_machine_enter();
    assert(guest_register==0x2468);
    atomic_store(&suspend_step,2);
    void_machine_leave();
    return NULL;
}
static void *suspend_self(void *unused) {
    (void)unused;
    prepare_suspend_worker(0);
    void_machine_enter(); void_machine_enter();
    guest_register=0x11223344;
    atomic_store(&suspend_step,2);
    assert(suspend_handle(0xFFFFFFFEu)==0);
    assert(local.depth==2 && guest_register==0x11223344 && !local.suspended);
    void_machine_leave(); void_machine_leave();
    atomic_store(&suspend_step,3);
    return NULL;
}
static void *suspend_after_kernel(void *unused) {
    (void)unused;
    prepare_suspend_worker(0);
    void_machine_enter(); guest_register=0x55667788;
    void_blocking_begin();
    atomic_store(&suspend_step,2);
    while(!atomic_load(&allow_kernel_return)) sched_yield();
    void_blocking_end();
    assert(guest_register==0x55667788 && local.depth==1);
    void_machine_leave(); atomic_store(&suspend_step,3);
    return NULL;
}
static void *suspend_after_yield(void *unused) {
    (void)unused;
    prepare_suspend_worker(0);
    void_machine_enter(); guest_register=0x13572468;
    atomic_store(&suspend_step,2);
    while(!machine_contended()) sched_yield();
    yield_hook();
    assert(guest_register==0x13572468);
    void_machine_leave(); atomic_store(&suspend_step,3);
    return NULL;
}
static void *suspend_lender(void *unused) {
    (void)unused;
    prepare_suspend_worker(0); t_urgent=1;
    machine_acquire();
    assert(t_borrowing==BORROW_PRODUCER);
    assert(suspend_handle(H_MAIN)==0);
    machine_release();
    return NULL;
}
static void *resume_lender(void *unused) {
    (void)unused;
    t_self=&local; local.depth=0; local.id=0x208;
    void_machine_enter();
    assert(resume_handle(H_MAIN)==1);
    void_machine_leave();
    return NULL;
}
static void check_suspend(void) {
    alarm(30);
    pthread_t worker;
    reset_suspend_case(); void_machine_enter();
    uint64_t next=atomic_load(&ticket_next);
    assert(!pthread_create(&worker,NULL,suspend_at_entry,NULL)); await_step(1);
    assert(suspend_handle(H_WORKER)==0 && suspend_handle(H_WORKER)==1);
    await_next_ticket(next+1);
    void_machine_leave(); void_machine_enter();
    assert(atomic_load(&suspend_step)==1); /* The parked worker released its ticket. */
    assert(resume_handle(H_WORKER)==2);
    void_machine_leave(); void_machine_enter();
    assert(atomic_load(&suspend_step)==1); /* Still suspended after only one resume. */
    assert(resume_handle(H_WORKER)==1);
    void_machine_leave(); finish_suspend_case(worker,2);

    reset_suspend_case(); void_machine_enter(); next=atomic_load(&ticket_next);
    assert(!pthread_create(&worker,NULL,suspend_at_entry,(void*)(uintptr_t)1)); await_step(1);
    await_next_ticket(next+1);
    void_machine_leave(); void_machine_enter();
    assert(atomic_load(&suspend_step)==1 && resume_handle(H_WORKER)==1);
    void_machine_leave(); finish_suspend_case(worker,2);

    reset_suspend_case();
    assert(!pthread_create(&worker,NULL,suspend_self,NULL)); await_step(2);
    void_machine_enter();
    assert(resume_handle(H_WORKER)==1);
    guest_register=0xCCAA;
    void_machine_leave(); finish_suspend_case(worker,3);

    reset_suspend_case();
    assert(!pthread_create(&worker,NULL,suspend_after_kernel,NULL)); await_step(2);
    void_machine_enter(); next=atomic_load(&ticket_next);
    assert(suspend_handle(H_WORKER)==0);
    atomic_store(&allow_kernel_return,1); await_next_ticket(next+1);
    void_machine_leave(); void_machine_enter();
    assert(atomic_load(&suspend_step)==2 && resume_handle(H_WORKER)==1);
    void_machine_leave(); finish_suspend_case(worker,3);

    reset_suspend_case();
    assert(!pthread_create(&worker,NULL,suspend_after_yield,NULL)); await_step(2);
    void_machine_enter(); assert(suspend_handle(H_WORKER)==0);
    void_machine_leave(); void_machine_enter();
    assert(atomic_load(&suspend_step)==2 && resume_handle(H_WORKER)==1);
    void_machine_leave(); finish_suspend_case(worker,3);

    reset_suspend_case(); void_machine_enter(); guest_register=0xAA55AA55;
    uint64_t serving=atomic_load(&ticket_serving);
    assert(!pthread_create(&worker,NULL,suspend_lender,NULL));
    while(atomic_load(&producer_ticket)!=serving+2u) sched_yield();
    pthread_t resumer; assert(!pthread_create(&resumer,NULL,resume_lender,NULL));
    await_next_ticket(serving+3u);
    assert(void_machine_lend_urgent() && guest_register==0xAA55AA55 && !local.suspended);
    assert(!pthread_join(worker,NULL) && !pthread_join(resumer,NULL));
    void_machine_leave(); reset_suspend_case();

    void_thread counter={0}; worker_object.data=&counter;
    void_machine_enter();
    for(unsigned count=0;count<127;++count) assert(suspend_handle(H_WORKER)==count);
    assert(suspend_handle(H_WORKER)==0xFFFFFFFFu && api_error==156 && counter.suspended==127);
    for(unsigned count=127;count;--count) assert(resume_handle(H_WORKER)==count);
    assert(!counter.suspended && resume_handle(H_WORKER)==0);
    assert(suspend_handle(0)==0xFFFFFFFFu && api_error==6);
    assert(resume_handle(0)==0xFFFFFFFFu && api_error==6);
    void_machine_leave(); worker_object.data=NULL;
    assert(atomic_load(&ticket_next)==atomic_load(&ticket_serving));
    puts("PASS thread suspend: nested counts, initial suspension, self/pseudo handle, nested machine claims, "
         "kernel return, reserved yield return, suspended urgent lender, 127-count limit, invalid handles; "
         "registers preserved and parked threads release the machine");
}
int main(void) {
    int result=check_existing_machine();
    assert(!result);
    check_suspend();
    return 0;
}
'''


def main():
    if platform.system() != 'Linux':
        raise SystemExit('Run this actual pthread regression in Linux/WSL')
    root = Path(__file__).resolve().parents[1]
    source = (root / 'android/host/threads.c').read_text()
    signatures = (*machine.SIGNATURES, 'void void_machine_enter(', 'void void_machine_leave(',
                  'static void_thread *thread_of_handle(', 'WINAPI_EXPORT(K32, SuspendThread, 1)',
                  'WINAPI_EXPORT(K32, ResumeThread, 1)')
    out = root / 'build/test/thread-suspend-host'
    out.mkdir(parents=True, exist_ok=True)
    existing = machine.TEST.replace('int main(void)', 'static int check_existing_machine(void)')
    # Shared utilities in the existing test are needed by the additional cases.
    fixture = out / 'probe.c'
    fixture.write_text(machine.PRELUDE + API + '\n'.join(machine.function(source, s) for s in signatures)
                       + existing + TEST)
    executable = out / 'check-thread-suspend'
    subprocess.run([shutil.which('clang') or shutil.which('clang-18') or 'clang', '-D_GNU_SOURCE', '-pthread', '-std=gnu11',
                    '-O2', '-Wall', '-Wextra', '-Werror', str(fixture), '-o', str(executable)], check=True)
    subprocess.run([str(executable)], check=True, timeout=45)


if __name__ == '__main__':
    main()
