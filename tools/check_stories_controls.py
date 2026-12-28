"""Run the actual shared owner and camera modules with recording guest boundaries."""
from pathlib import Path
import audio_probe,build_android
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
       f'#include "{(root/"android/host/ui_tips.h").as_posix()}"\nvoid s2_ui_tip_pump(uint32_t m,uint32_t r){{(void)m;(void)r;}}\nint s2_ui_tip_request(int x,int y,int hold){{tip_x=x;tip_y=y;(void)hold;return 1;}}\nvoid s2_world_label_install(void){{}}\n'
       f'#include "{(root/"tools/fixtures/family_name_none.h").as_posix()}"',
       (root/'android/host/cheat_registry.h').read_text(encoding='utf-8'),binding_header,
       (root/'android/host/graphics_preset.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_preview.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_caf.h').read_text(encoding='utf-8').replace('#include "edition_binding.h"',''),
       (root/'android/host/stories_scale.h').read_text(encoding='utf-8'),
       (root/'android/host/preview_budget.h').read_text(encoding='utf-8'),
       (root/'android/host/ui_targets.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_swipe.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_controls_ops.h').read_text(encoding='utf-8'),
       (root/'android/host/stories_input.h').read_text(encoding='utf-8').replace('#include <stdint.h>',''),
       (root/'android/host/view_map.h').read_text(encoding='utf-8')]
for name in ('stories_originals.c','camera_motion.c','controls_binding.c','pie_hit.c','ui_targets.c','stories_widgets.c','stories_tools.c','stories_fill.c','preview_budget.c','stories_scale.c','stories_caf.c','stories_swipe.c','stories_preview.c','stories_targets.c','stories_catalog.c','stories_rewards.c','stories_text.c','stories_controls.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    if name=='stories_controls.c': # with its Java entry points; the fixture has a Java environment and a window
        text=text.replace('#include <android/native_window.h>\n','').replace('#ifdef __ANDROID__','#if 1')
    text='\n'.join(line for line in text.splitlines() if not line.startswith('#include "') and line!='#include <stdatomic.h>')
    parts.append(text)
present=(root/'android/render/s2r_present.c').read_text(encoding='utf-8')
fit=present[present.index('void s2r_fit('):];fit='static '+fit[:fit.index('\n}')+3]
jni=next(build_android.NDK.glob('toolchains/llvm/prebuilt/*/sysroot/usr/include/jni.h')).as_posix()
parts.insert(0,'#pragma clang diagnostic push\n#pragma clang diagnostic ignored "-Weverything"\n'
    f'#include "{jni}"\n#pragma clang diagnostic pop\n#undef JNIEXPORT\n#define JNIEXPORT\n'+fit+'static int tip_x,tip_y;\n'
    +(root/'android/host/frame_stats.h').read_text(encoding='utf-8')+'int s2_policy_fps_limit(void);int s2r_selected_backend(void);int s2_cheat_testing_enabled(void);int s2_setting_java_bind(JNIEnv *env,jobject activity);\n')
source=fixture.replace('/* INSERT HEADERS AND PRODUCTION HERE */','\n'.join(parts))
menu=(root/'android/host/sims2_cs_menu.c').read_text(encoding='utf-8')
inertia=menu[menu.index('static _Atomic uint64_t cs_scroll_token;'):menu.index('/* UI-only provenance:')].replace('_Atomic uint64_t','uint64_t')
inertia='#define atomic_load(p) __atomic_load_n((p),__ATOMIC_SEQ_CST)\n#define atomic_store(p,v) __atomic_store_n((p),(v),__ATOMIC_SEQ_CST)\n'+inertia
source=source.replace('static void widget_cases(', 'static unsigned s2_touch_layout_epoch(void){return observed.epoch;}\nstatic int s2_touch_wheel_send(int x,int y,int amount){void_input_mouse_warp(x,y);void_input_mouse_wheel(amount*120);return amount?120:0;}\n'+inertia.replace('int s2_touch_wheel_send(int x,int y,int amount);','')+'\nstatic void widget_cases(',1)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
for edition in ('PS','LS'):
    audio_probe.compile_probe('controls-'+edition,source,{},
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function','/clang:-Wno-unused-but-set-variable']+(['/DTEST_LS'] if edition=='LS' else []),compiler_override=audio_probe.CLANG)
