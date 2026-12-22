"""Run the actual shared owner and camera modules with recording guest boundaries."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
fixture=(root/'tools/fixtures/stories_controls.c').read_text(encoding='utf-8')
header=(root/'android/host/camera_motion.h').read_text(encoding='utf-8').replace('#include <pthread.h>','')
binding_header=(root/'android/host/controls_binding.h').read_text(encoding='utf-8')
binding_header=binding_header.replace('#include "edition_binding.h"','').replace('#include "camera_motion.h"','')
binding_header=binding_header.replace('#include "stories_widgets.h"','')
binding_header=binding_header.replace('#include "stories_tools.h"','')
binding_header=binding_header.replace('#include "stories_catalog.h"','')
binding_header=binding_header.replace('#include "stories_text.h"','')
parts=[(root/'android/host/stories_fill.h').read_text().replace('#include "stories_tools.h"',''),(root/'android/host/stories_originals.h').read_text(),f'#include "{(root/"android/host/sims2_edition.h").as_posix()}"',
       f'#include "{(root/"android/host/sims2_settings.h").as_posix()}"',header,
       (root/'android/host/stories_widgets.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_tools.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_targets.h').read_text(encoding='utf-8').replace('#include "sims2_settings.h"','').replace('#include "stories_tools.h"',''),
       (root/'android/host/stories_catalog.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_rewards.h').read_text().replace('#include "stories_catalog.h"',''),
       (root/'android/host/stories_text.h').read_text(encoding='utf-8'),
       (root/'android/host/cheat_registry.h').read_text(encoding='utf-8'),binding_header,
       (root/'android/host/graphics_preset.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_preview.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_caf.h').read_text(encoding='utf-8').replace('#include "edition_binding.h"',''),
       (root/'android/host/stories_scale.h').read_text(encoding='utf-8'),
       (root/'android/host/preview_budget.h').read_text(encoding='utf-8'),
       (root/'android/host/ui_targets.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_controls_ops.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_input.h').read_text(encoding='utf-8').replace('#include <stdint.h>','')]
for name in ('stories_originals.c','camera_motion.c','controls_binding.c','pie_hit.c','ui_targets.c','stories_widgets.c','stories_tools.c','stories_fill.c','preview_budget.c','stories_scale.c','stories_caf.c','stories_preview.c','stories_targets.c','stories_catalog.c','stories_rewards.c','stories_text.c','stories_controls.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    text='\n'.join(line for line in text.splitlines() if not line.startswith('#include "') and line!='#include <stdatomic.h>')
    parts.append(text)
source=fixture.replace('/* INSERT HEADERS AND PRODUCTION HERE */','\n'.join(parts))
menu=(root/'android/host/sims2_cs_menu.c').read_text(encoding='utf-8')
inertia=menu[menu.index('static _Atomic uint64_t cs_scroll_token;'):menu.index('/* UI-only provenance:')].replace('_Atomic uint64_t','uint64_t')
inertia='#define atomic_load(p) __atomic_load_n((p),__ATOMIC_SEQ_CST)\n#define atomic_store(p,v) __atomic_store_n((p),(v),__ATOMIC_SEQ_CST)\n'+inertia
source=source.replace('static void widget_cases(', 'static unsigned s2_touch_layout_epoch(void){return observed.epoch;}\nstatic int s2_touch_wheel_send(int x,int y,int amount){void_input_mouse_warp(x,y);void_input_mouse_wheel(amount*120);return amount?120:0;}\n'+inertia.replace('int s2_touch_wheel_send(int x,int y,int amount);','')+'\nstatic void widget_cases(',1)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
for edition in ('PS','LS'):
    audio_probe.compile_probe('controls-'+edition,source,{},
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function']+(['/DTEST_LS'] if edition=='LS' else []),compiler_override=audio_probe.CLANG)
