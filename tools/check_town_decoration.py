"""The turn button for decorations held over the town, Legacy and Castaway: the actual tool query and hold of
stories_tools.c on a guest memory of the original tool's layout, and its callers."""
from pathlib import Path
import audio_probe
root=Path(__file__).resolve().parents[1]
host=root/'android/host'
text=(host/'stories_tools.c').read_text(encoding='utf-8')
start,end=text.find('static const struct decoration_tool'),text.find('static _Atomic unsigned build_mode;')
assert 0<=start<end,'stories_tools.c does not know the decoration tool of the town'
production=text[start:end]
source=(root/'tools/fixtures/town_decoration.c').read_text(encoding='utf-8').replace('/* PRODUCTION */',production)
for edition,name in ((0,'Legacy'),(1,'Castaway'),(2,'Pet Stories'),(3,'Life Stories')):
    audio_probe.compile_probe('town-decoration-%d'%edition,source,{},compiler_override=audio_probe.CLANG,
        extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function',f'/DTEST_ED={edition}'])
# The kind reaches Java: Legacy and Castaway publish it in the town, and the gesture of a held lot serves it.
touch=(host/'sims2_touch.c').read_text(encoding='utf-8')
pump=touch[touch.index('void s2_touch_pump(void)'):]
for part in ('s2_decoration_tool_kind(tool)','s2_decoration_hold(tool)','s2_decoration_pump(fill_binding)','lot == S2_TOUCH_TOWN'):
    assert part in pump,'s2_touch_pump: '+part
assert 'kind?kind:s2_decoration_tool_kind(tool)' in text,'s2_build_tool_kind'
layer=(root/'android/app/src/org/sims2/port/TouchLayer.java').read_text(encoding='utf-8')
navigation=layer[layer.index('private boolean navigation(){'):][:260]
assert navigation.index('!townLotGesture()')<navigation.index(';'),'Castaway pans the camera instead of moving the decoration'
assert '(int)next==TOWN_LOT_TOOL||tool==TOWN_LOT_TOOL' in layer,'Castaway keeps an old tool in the town'
assert '!(mode==TOWN&&(int)expected==TOWN_LOT_TOOL)' in layer,'Castaway asks for targets under a held decoration'
print('town decoration: PASS')
