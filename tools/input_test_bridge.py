"""Recording JNI boundary for narrow Android input fixtures; no gesture policy."""
import re
from pathlib import Path
def recording_bridge(source):
    path=Path(__file__).resolve().parents[1]/'android/app/src/org/sims2/port/GameInput.java'
    production=path.read_text(encoding='utf-8')
    lines=['package org.sims2.port; final class GameInput {']
    for name in sorted(set(re.findall(r'GameInput\.(\w+)',source))):
        match=re.search(r'    static ([\w.\[\]]+) '+re.escape(name)+r'\(([^\n]*)\) \{',production)
        assert match,name
        result,args=match.groups()
        values=','.join(re.search(r'(\w+)$',x.strip())[1] for x in args.split(',') if x.strip())
        lines.append(f'static {result} {name}({args})'+'{'+('' if result=='void' else 'return ')+f'GameActivity.{name}({values});'+'}')
    return '\n'.join(lines+['}'])
