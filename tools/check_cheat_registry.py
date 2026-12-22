"""Run the actual shared registry and typed runtime edition table."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
parts=[]
for name in ('edition_binding.h','sims2_settings.h','cheat_registry.h','cheat_registry.c'):
    text=(root/'android/host'/name).read_text(encoding='utf-8')
    if name=='sims2_settings.h':
        import re
        text=re.search(r'enum \{[^}]*S2_SLIDER_[^}]*\};',text,re.S).group(0)
    parts.append('\n'.join(line for line in text.splitlines() if not line.startswith('#include "')))
source=(root/'tools/fixtures/cheat_registry.c').read_text(encoding='utf-8').replace('/* INSERT PRODUCTION */','\n'.join(parts))
audio_probe.compile_probe('cheat-registry',source,{},('/experimental:c11atomics',))
