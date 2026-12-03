"""Build a probe that faults while holding the log mutex and reaches the prior handler."""
import subprocess

import build_android as B
from check_virtual_query import function


def main():
    text = (B.ROOT / 'android/host/core.c').read_text()
    prelude = r'''
#define _GNU_SOURCE
#include <signal.h>
#include <errno.h>
#include <stdlib.h>
#include <time.h>
#include <stdatomic.h>
#include <pthread.h>
#include <stdio.h>
#include <stdint.h>
#include <stdarg.h>
#include <string.h>
#include <unistd.h>
#include <android/log.h>
#define VOID_GUEST_BASE 0x2000000000ull
#define VOID_GUEST_SPAN 0x100000000ull
static int log_in_signal,crash_marker=-1;
static atomic_int dumping;
static int port_crash_marker_open(void){return -1;}
static void port_crash_marker_signal(int fd,int signal){(void)fd;(void)signal;}
static int void_fault_guest(uintptr_t address,uint32_t *guest){(void)address;(void)guest;return 0;}
static struct sigaction previous_actions[SIGSYS+1];
static void void_dump_state(const char *why){(void)why;}
'''
    functions = (B.ROOT/'android/host/log_queue.inc').read_text(encoding='utf-8') + '\n' + '\n'.join(function(text, name) for name in (
        'static void on_signal(', 'void void_install_fault_handlers('))
    checks = r'''
static void previous(int signal){_exit(signal==SIGABRT?71:72);}
int main(void){
 signal(SIGABRT,previous);void_install_fault_handlers();
 pthread_mutex_lock(&log_io);raise(SIGABRT);return 73;
}
'''
    out = B.ROOT / 'build/test/signal-chain'
    out.mkdir(parents=True, exist_ok=True)
    source, binary = out/'check.c', out/'check-signal-chain'
    source.write_text(prelude + functions + checks)
    subprocess.run([str(B.CLANG), *B.HOST_FLAGS, '-Wl,-z,max-page-size=16384',
                    str(source), '-llog', '-o', str(binary)], cwd=B.ROOT, check=True)
    print('PASS signal probe compilation; selected-device execution must return 71 without hanging:', binary)


if __name__ == '__main__':
    main()
