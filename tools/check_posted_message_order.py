"""Posted messages leave the guest queue before queued host input, as on Windows.

A pie menu ends its modal loop with a posted message and then reads the picked entry from the
window. When input queued behind the click ran first, the entry changed and the game crashed.
"""
import ctypes
import re
from pathlib import Path
import subprocess
import tempfile

from build_android import CLANG, ROOT
from check_virtual_query import function


def main():
    source = (ROOT / 'android/host/user32.c').read_text(encoding='utf-8')
    for name in ('PostThreadMessageA', 'PostMessageA'):
        body = source[source.index('WINAPI_EXPORT(U32, %s,' % name):]
        assert ', 0, 0, 1);' in body[:body.index('\n}')], name + ' does not mark its message as posted'
    code = r'''
typedef unsigned int uint32_t;
#define WM_QUIT 0x12u
static uint32_t void_tick_ms(void){return 0;}
''' + source[source.index('typedef struct {\n    uint32_t hwnd, msg, wparam'):source.index('static queue_t queues[32];')]
    # Queue cancellation now shares the touch-query channel; use production constants.
    header = (ROOT / 'android/host/input.h').read_text(encoding='utf-8')
    for name in ('VOID_TOUCH_QUERY_MESSAGE', 'VOID_TOUCH_QUERY_COOKIE', 'VOID_TOOL_CANCEL_COOKIE'):
        code += re.search(r'^#define ' + name + r' .+$', header, re.M)[0] + '\n'
    code += ''.join(function(source, name) for name in
                    ('static int matches(', 'static int queue_first(', 'static int queue_take('))
    code += r'''
static queue_t q;
__declspec(dllexport) void reset(int head){q.head=head;q.count=0;q.quit=0;}
__declspec(dllexport) void add(uint32_t msg,uint32_t id,unsigned posted){
    qmsg_t *m=&q.items[(q.head+q.count++)%1024];
    m->hwnd=1;m->msg=msg;m->wparam=0;m->lparam=id;m->posted=posted;
}
__declspec(dllexport) int take(uint32_t lo,uint32_t hi,int remove){
    qmsg_t m;return queue_take(&q,0,lo,hi,remove,&m)?(int)m.lparam:-1;
}
'''
    move, down, up, key, timer, size, end, marker = 0x200, 0x201, 0x202, 0x100, 0x113, 5, 0xC123, 0x7FFF0001
    with tempfile.TemporaryDirectory(prefix='sims2-posted-order-') as directory:
        base = Path(directory)
        cfile, obj, library = base / 'check.c', base / 'check.obj', base / 'check.dll'
        cfile.write_text(code)
        subprocess.run([str(CLANG), '--target=x86_64-pc-windows-msvc', '-O2', '-fno-builtin', '-fno-stack-protector',
                        '-mno-stack-arg-probe', '-c', str(cfile), '-o', str(obj)], check=True)
        subprocess.run([str(CLANG.with_name('ld.lld.exe')), '-flavor', 'link', '/dll', '/noentry', '/out:' + str(library),
                        str(obj)], check=True)
        dll = ctypes.CDLL(str(library))
        cases = [
            ('end of a modal window before a queued second tap', [(move, 0), (down, 0), (marker, 0), (up, 0), (end, 1)], [4, 0, 1, 2, 3]),
            ('posted messages keep their own order', [(key, 0), (end, 1), (timer, 0), (end, 1)], [1, 3, 0, 2]),
            ('input keeps its own order', [(move, 0), (down, 0), (up, 0)], [0, 1, 2]),
            ('no overtaking of a resize', [(size, 0), (move, 0), (end, 1)], [0, 2, 1]),
            ('typed characters stay in order', [(key, 0), (key, 0), (0x102, 0)], [0, 1, 2]),
            ('the character of a key goes to the window that its key-down ends', [(0x102, 1), (end, 1)], [0, 1]),
            ('a translated character comes before the next key', [(key, 0), (0x102, 1)], [1, 0]),
        ]
        for title, items, expected in cases:
            for head in (0, 1021):  # the ring wraps
                dll.reset(head)
                for i, (msg, posted) in enumerate(items):
                    dll.add(msg, i, posted)
                got = [dll.take(0, 0, 1) for _ in items]
                assert got == expected and dll.take(0, 0, 1) == -1, (title, head, got)
            print('PASS', title)
        dll.reset(0)
        dll.add(move, 0, 0); dll.add(end, 1, 1)
        assert dll.take(0x200, 0x20E, 0) == 0 and dll.take(0, 0, 0) == 1 and dll.take(0x200, 0x20E, 1) == 0
        print('PASS filtered and peek-only reads')
        handle = dll._handle
        del dll
        ctypes.windll.kernel32.FreeLibrary(ctypes.c_void_p(handle))


if __name__ == '__main__':
    main()
