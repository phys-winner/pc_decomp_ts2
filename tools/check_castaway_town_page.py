"""An options page of the Castaway neighborhood gets the 600 high canvas, everything else there keeps the compact one.

python -B tools/check_castaway_town_page.py --cc "zig cc"
Runs the production window walk, page test and canvas choice (s2_fit_tick) on a window tree as seen on a phone.
"""
import argparse
import re
import shlex
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

import zig_build
from check_virtual_query import function

HOST = Path(__file__).resolve().parent.parent / 'android/host'
FIXTURE = r'''
#include <assert.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
static uint8_t memory[0x4000];
static uint32_t at(uint32_t a) { return a == 0x014440ECu ? 0x3F00 : a; }
#define MEM32(a) (*(uint32_t *)(memory + at(a)))
static int void_vm_readable(uint32_t a, uint32_t n) { a = at(a); return a >= 0x100 && a + n <= sizeof memory; }
enum { MANAGER = 0x100, ROOT = 0x400, HUD = 0x600, OPTIONS = 0x800, ICONS = 0xA00, DRAWER = 0xC00, PAGE = 0xE00, TOP = 0x3000 };
static int ui_scale, adaptive_ui = 1, screen_w = 2340, screen_h = 1080, asked_w, asked_h;
static unsigned ui_fit_height_depth, tracked;
static uint32_t lot_card,graphics_panel;
static double ui_applied_factor = 1;
static void s2_game_resolution(int *w, int *h) { *w = screen_w; *h = screen_h; }
unsigned s2_cs_tracked_mode(uint32_t owner) { return owner ? tracked : 0; }
static uint32_t s2_touch_cs_owner_manager(void) { return MANAGER; }
static uint32_t cs_visible_lot_card(uint32_t m, uint32_t r) { assert(m == MANAGER && r == ROOT); return lot_card; }
static uint64_t clock_ns=1;
static uint64_t void_monotonic_ns(void) { return clock_ns; }
static void s2_touch_cs_ui_layout(int w, int h) { asked_w = w; asked_h = h; MEM32(ROOT + 0x2C) = w; MEM32(ROOT + 0x30) = h; }
static void void_log(const char *f, ...) { (void)f; }
static void cs_fit_window(uint32_t m, uint32_t r, uint32_t c, int w, int h) { (void)m; (void)r; (void)c; (void)w; (void)h; }
static void cs_fit_panels(uint32_t m, uint32_t r) { (void)m; (void)r; }
static int main_thread, attempts, ok, replays;
static int minimal_requested=-1,minimal_resume,minimal_startup,minimal_applying;
static int void_is_main_guest_thread(void){return main_thread;}
static uint64_t minimal_retry;
static int s2_graphics_preset_pending(void){return 0;}
static int s2_graphics_preset_desired(void){return 0;}
static void s2_graphics_choices_tick(void){assert(main_thread && minimal_applying);++replays;}
static int minimal_user_pending,minimal_graphics,ui_fit_option,refreshes;
static uint32_t graphics_panel_table;
typedef int void_regs;
static void void_regs_save(void_regs *r){*r=1;}
static void void_regs_load(void_regs *r){assert(*r==1);}
static int s2_is_castaway(void){return 1;}
static void void_call_guest_this(uint32_t fn,uint32_t self,int n,void *args){
    assert(fn==0x50AF70 && self==graphics_panel && !n && !args);++refreshes;
}
static int s2_graphics_preset_active(void){return attempts<=3;}
static int s2_graphics_preset_apply(int on,int resume,void *guard,void *scope){
    assert(!guard && !scope && main_thread && minimal_applying && replays && on && resume==(attempts==2));
    ++attempts;return ok;
}
static int s2_graphics_preset_user_try(int on,void *guard,void *scope){
    assert(!guard && !scope && !on && main_thread && minimal_applying && minimal_user_pending);
    ++attempts;return ok?1:-1;
}
/* PRODUCTION */
static void children(uint32_t parent, uint32_t a, uint32_t b, uint32_t c)
{
    uint32_t list = TOP + (parent >> 4) * 4, head = list + 8, node = head, all[] = {a, b, c};
    MEM32(parent + 0x54) = list; MEM32(list) = head;
    for (unsigned n = 0; n < 3 && all[n]; ++n) {
        uint32_t next = head + 0x10 * (n + 1);
        MEM32(node) = next; MEM32(next + 8) = all[n]; MEM32(all[n] + 4) = MANAGER; MEM32(all[n] + 0x58) = parent;
        node = next;
    }
    MEM32(node) = head;
}
static void shown(uint32_t window, uint32_t id, int on) { MEM32(window + 0x10) = id; MEM32(window + 0xD8) = on ? 3 : 2; }
static int height(int scale, unsigned mode)
{
    ui_scale = scale; tracked = mode; s2_fit_tick();
    assert(asked_w >= (mode == 8 || mode == 9 || !mode ? 800 : 1024));
    return asked_h;
}
int main(void)
{
    MEM32(0x014440ECu) = 0x200; MEM32(MANAGER + 0x40) = ROOT; MEM32(ROOT + 4) = MANAGER;
    children(ROOT, HUD, OPTIONS, 0); children(OPTIONS, ICONS, PAGE, 0); children(ICONS, DRAWER, 0, 0);
    children(HUD, 0, 0, 0); children(PAGE, 0, 0, 0); children(DRAWER, 0, 0, 0);
    shown(HUD, 0x4BE6ED7D, 1); shown(ICONS, 0xA200, 1); shown(PAGE, 0x00800600, 1); shown(DRAWER, 0xA240, 0);
    const int scales[] = {100, 125, 150, 200, 250, 299, 300, 400, 500};
    for (unsigned n = 0; n < sizeof scales / sizeof *scales; ++n)
        for (unsigned mode = 8; mode < 10; ++mode) {
            shown(OPTIONS, 0, 1); shown(PAGE, 0x00800600, 1); shown(DRAWER, 0xA240, 0);
            int page = height(scales[n], mode);
            assert(page >= 600); /* the tallest page, the credits, has 580 */
            assert(height(scales[n], mode) == page); /* stays, the page does not make it flicker */
            shown(PAGE, 0x00800600, 0); shown(DRAWER, 0xA240, 1); int icons = height(scales[n], mode);
            shown(OPTIONS, 0, 0); shown(PAGE, 0x00800600, 1); int closed = height(scales[n], mode); /* the page id stays below a hidden root */
            assert(icons == closed && closed >= 360 && closed <= page && (scales[n] < 299 || closed < 480));
            shown(OPTIONS, 0, 1); shown(ICONS, 0xA200, 0); assert(height(scales[n], mode) == closed); /* another panel's page */
            shown(ICONS, 0xA200, 1);
        }
    /* A lot never asks for it, a loading screen has the full canvas anyway. */
    assert(height(300, 2) < 480 && height(300, 4) < 480 && height(300, 0) == 600);
    minimal_startup=1;height(300,8);assert(!attempts&&!replays);
    main_thread=1;height(300,0);assert(!attempts&&!replays);
    height(300,8);assert(attempts==1&&minimal_startup);
    height(300,8);assert(attempts==1);clock_ns+=1000000000;
    ok=1;height(300,8);assert(attempts==2&&!minimal_startup);
    minimal_resume=1;height(300,2);assert(attempts==3&&!minimal_resume);
    minimal_requested=0;minimal_user_pending=1;ok=0;graphics_panel=PAGE;graphics_panel_table=MEM32(PAGE);
    height(300,0);assert(attempts==4&&!minimal_requested&&minimal_user_pending&&!refreshes);
    height(300,0);assert(attempts==4);clock_ns+=1000000000;
    ok=1;height(300,0);assert(attempts==5&&minimal_requested==-1&&!minimal_user_pending&&!minimal_graphics&&refreshes==1);
    puts("PASS: Castaway startup, resume, user off, retry, owner and menu guards");
    puts("PASS: Castaway neighborhood pages are whole at every UI scale; drawer, HUD and lots keep the compact canvas");
}
'''


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cc', default='zig cc')
    args = parser.parse_args()
    touch = (HOST / 'sims2_touch.c').read_text(encoding='utf-8')
    settings = (HOST / 'sims2_settings.c').read_text(encoding='utf-8')
    tick = function(settings, 'void s2_fit_tick(void)')
    tick = tick[:tick.index('#endif')].replace('#ifdef VOID_HAS_CASTAWAY\n', '').replace('if (s2_is_castaway())', '') + '}\n'
    assert not re.search(r'^#', tick, re.M)
    code = '\n'.join((function(touch, 'static uint32_t touch_visible_window('), function(touch, 'int s2_cs_town_page('),
                      function(settings, 'static double ui_bounded_factor('),
                      function(settings, 'static int apply_minimal_graphics(int on, int resume)\n{'),
                      function(settings, 'static void graphics_tick('), tick))
    with TemporaryDirectory(prefix='town-page-', ignore_cleanup_errors=True) as scratch:
        temp = Path(scratch)
        (temp / 'fixture.c').write_text(FIXTURE.replace('/* PRODUCTION */', code), encoding='utf-8')
        exe = temp / 'fixture.exe'
        zig_build.run([*shlex.split(args.cc), '-std=gnu11', '-Wall', '-Wextra', '-Werror', '-Wno-unused-function',
                       str(temp / 'fixture.c'), '-o', str(exe), '-lm'], cwd=temp, check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == '__main__':
    main()
