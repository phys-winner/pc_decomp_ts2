"""Execute the actual shared rewards core against recording original guest boundaries."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
source=(root/'tools/fixtures/stories_rewards.c').read_text()
headers=f'#include "{(root/"android/host/edition_binding.h").as_posix()}"\n'+(root/'android/host/stories_catalog.h').read_text()+(root/'android/host/stories_rewards.h').read_text().replace('#include "stories_catalog.h"','')
body=(root/'android/host/stories_rewards.c').read_text();body='\n'.join(line for line in body.splitlines() if not line.startswith('#include "'))
source=source.replace('/* HEADERS */',headers).replace('/* PRODUCTION */',body)
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
for edition,name in ((1,'CS'),(2,'PS'),(3,'LS')):
 audio_probe.compile_probe('rewards-'+name,source,{},compiler_override=audio_probe.CLANG,extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function',f'/DTEST_ED={edition}'])
