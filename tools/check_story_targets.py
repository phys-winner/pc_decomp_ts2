"""Execute shared CS/PS/LS sampler with recording original guest boundaries."""
import re
from pathlib import Path
import audio_probe,check_touch
root=Path(__file__).resolve().parents[1]
headers='\n'.join((root/'android/host'/name).read_text(encoding='utf-8') for name in ('stories_tools.h','stories_targets.h'))
headers='\n'.join(line for line in headers.splitlines() if not line.startswith('#include "'))
settings=(root/'android/host/sims2_settings.h').read_text(encoding='utf-8')
start=settings.index('enum { S2_WORLD_PICK_RADIUS');end=settings.index('int s2_touch_world_targets',start)
types=settings[start:end]
sources=(root/'android/host/stories_targets.c').read_text(encoding='utf-8')
sources='\n'.join(line for line in sources.splitlines() if not line.startswith('#include "'))
tools=(root/'android/host/controls_binding.c').read_text(encoding='utf-8')
tables='\n'.join(re.search(r'static const s2_tool_binding '+ed+r'_tools=\{.*?\};',tools,re.S)[0] for ed in ('cs','ps','ls'))
selection=check_touch.method((root/'android/host/stories_tools.c').read_text(encoding='utf-8'),'int s2_tools_selection(')
fixture=(root/'tools/fixtures/story_targets.c').read_text(encoding='utf-8')
edition=(root/'android/host/edition_binding.h').as_posix()
source=fixture.replace('/* PRODUCTION */',f'#include "{edition}"\n'+types+'\n'+headers+'\n'+tables+'\n'+selection+'\n'+sources)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('story-targets',source,{},compiler_override=audio_probe.CLANG,
    extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function'])
