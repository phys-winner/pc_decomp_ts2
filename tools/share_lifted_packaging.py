"""Guarded packaging/extraction integration for a proved shared-native set.

RECOMP_SHARE_LIFTED defaults off. Enabling it requires a complete, hash-pinned
RECOMP_SHARE_MANIFEST, both ABIs, and the same roots passed to the packager.
Launcher sources are transformed only in the packager's owned build copy.
"""
from pathlib import Path
import hashlib
import io
import json
import os
import re

ROOT=Path(__file__).resolve().parents[1]
NAME=re.compile(r'[A-Za-z0-9_]+\Z')

def enabled():return os.environ.get('RECOMP_SHARE_LIFTED','0')=='1'

def origin_runpath(paths):
    return any(part in ('$ORIGIN','${ORIGIN}') for path in paths for part in path.split(':'))

def order(graph,root):
    seen=set();visiting=set();result=[]
    def visit(name):
        if not NAME.fullmatch(name):raise ValueError('Invalid native library name: '+name)
        if name in seen:return
        if name in visiting:raise ValueError('Native dependency cycle: '+name)
        if name not in graph:raise ValueError('Missing native dependency: '+name)
        visiting.add(name)
        for child in graph[name]:visit(child)
        visiting.remove(name);seen.add(name);result.append(name)
    visit(root)
    return result[:-1]

def elf_info(path,abi):
    from elftools.elf.elffile import ELFFile
    data=path.read_bytes();elf=ELFFile(io.BytesIO(data))
    if elf['e_type']!='ET_DYN' or elf.elfclass!=(32 if abi=='arm32' else 64) or elf['e_machine']!=('EM_ARM' if abi=='arm32' else 'EM_AARCH64'):
        raise ValueError(f'Wrong shared-library ABI: {path}')
    dynamic=elf.get_section_by_name('.dynamic')
    needed=[tag.needed for tag in dynamic.iter_tags() if tag.entry.d_tag=='DT_NEEDED']
    names=[tag.soname for tag in dynamic.iter_tags() if tag.entry.d_tag=='DT_SONAME']
    paths=[str(tag.runpath) for tag in dynamic.iter_tags() if tag.entry.d_tag=='DT_RUNPATH']
    return dict(sha256=hashlib.sha256(data).hexdigest(),needed=needed,soname=names[0] if names else None,runpath=paths)

def load_manifest(abis,libraries,stories):
    if not enabled():return None
    name=os.environ.get('RECOMP_SHARE_MANIFEST')
    if not name:raise ValueError('RECOMP_SHARE_MANIFEST is required when sharing is enabled')
    manifest_path=Path(name).resolve();manifest=json.loads(manifest_path.read_bytes())
    if manifest.get('version')!=1:raise ValueError('Unknown shared native manifest version')
    source_path=Path(manifest['source_manifest']);source_path=source_path if source_path.is_absolute() else ROOT/source_path
    source_data=source_path.read_bytes()
    if hashlib.sha256(source_data).hexdigest()!=manifest['source_manifest_sha256']:raise ValueError('Sharing source manifest changed')
    for row in json.loads(source_data)['files']:
        current=ROOT/row['path']
        if not current.is_file() or hashlib.sha256(current.read_bytes()).hexdigest()!=row['sha256']:
            raise ValueError('Native sharing inputs changed; rebuild both ABIs: '+row['path'])
    if set(abis)!={'arm32','arm64'}:raise ValueError('A shared-native deliverable requires both ABIs')
    supplied={abi:{'sims2':Path(libraries[abi]).resolve()} for abi in abis}
    for ed,values in stories.items():
        key='simsps' if ed=='petstories' else 'simsls'
        for abi,path in values['engines'].items():supplied[abi][key]=Path(path).resolve()
    manifest['_inputs']=[manifest_path];manifest['_graphs']={}
    for abi in abis:
        records={**manifest['libraries'][abi],**manifest['roots'][abi]}
        graph={key:list(row.get('dependencies',[])) for key,row in records.items()}
        for key,row in records.items():
            if not NAME.fullmatch(key):raise ValueError('Invalid native library key')
            path=Path(row['path']);path=path if path.is_absolute() else ROOT/path;path=path.resolve()
            info=elf_info(path,abi)
            if info['sha256']!=row['sha256']:raise ValueError('Shared native input changed: '+str(path))
            expected='lib'+key+'.so'
            if info['soname'] and info['soname']!=expected:raise ValueError('Shared native SONAME mismatch: '+str(path))
            owned_needed={n[3:-3] for n in info['needed'] if n.startswith('lib') and n.endswith('.so') and n[3:-3] in records}
            if owned_needed!=set(graph[key]):raise ValueError('Manifest/DT_NEEDED mismatch for '+key)
            if graph[key] and not origin_runpath(info['runpath']):raise ValueError('Missing root dependency runpath: '+str(path))
            if key in supplied[abi] and supplied[abi][key]!=path:raise ValueError('Packager root differs from sharing manifest: '+key)
            row['_path']=path;manifest['_inputs'].append(path)
            order(graph,key)
        if not set(supplied[abi])<=set(manifest['roots'][abi]):raise ValueError('A selected root has no sharing receipt')
        manifest['_graphs'][abi]=graph
    return manifest

def prepare_assets(manifest,assets):
    if manifest is None:return
    for abi,graph in manifest['_graphs'].items():
        folder=assets/'native'/('armeabi-v7a' if abi=='arm32' else '')
        folder.mkdir(parents=True,exist_ok=True)
        text='# Shared native dependency graph v1; prepare all, then load the selected root.\n'
        text+=''.join(' '.join([key,*graph[key]])+'\n' for key in sorted(graph))
        (folder/'dependencies.txt').write_text(text,encoding='ascii',newline='\n')

def java_sources(manifest,sources,output):
    if manifest is None:return sources
    originals=[p for p in sources if p.name=='NativeLibrary.java']
    if len(originals)!=1:raise ValueError('Expected exactly one NativeLibrary.java')
    original=originals[0];text=original.read_text(encoding='utf-8')
    need='static boolean needsUnpack(Context context, String library) {'
    prepare='static File prepare(Context context, String library) throws IOException {'
    if text.count(need)!=1 or text.count(prepare)!=1:raise ValueError('NativeLibrary integration anchors changed')
    text=text.replace(need,need+'\n        if (SharedNativeLibraries.needsUnpack(context, library)) return true;\n        try { library = SharedNativeLibraries.root(context, library); } catch (IOException error) { return true; }',1)
    text=text.replace(prepare,prepare+'\n        library = SharedNativeLibraries.root(context, library);\n        SharedNativeLibraries.prepare(context, library);',1)
    copy=output/'shared-native-java/NativeLibrary.java';copy.parent.mkdir(parents=True,exist_ok=True);copy.write_text(text,encoding='utf-8',newline='\n')
    extra=[ROOT/'android/host/SharedNativeLibraries.java']
    graph_source=ROOT/'android/app/src/org/sims2/port/NativeGraph.java'
    if 'NativeGraph' in text and graph_source not in sources:extra.append(graph_source)
    return [copy if p==original else p for p in sources]+extra

def pack(manifest,abi,apk,native,strip_library,compress_library,output,low_memory=False):
    if manifest is None:return []
    records=dict(manifest['libraries'][abi])
    # The CS root is a fourth asset; B, PS and LS are packed by existing paths.
    records.update({key:row for key,row in manifest['roots'][abi].items() if key=='simscs'})
    rows=[]
    for key,row in sorted(records.items()):
        filename='lib'+key+'.so';target=output/'shared-native-stripped'/abi/filename;target.parent.mkdir(parents=True,exist_ok=True)
        stripped=strip_library(row['_path'],target)
        packed,digest,size,sizes=compress_library(stripped,'armthumb' if abi=='arm32' else 'arm64',low_memory=low_memory)
        import zipfile
        apk.write(packed,native+'/'+filename+'.xz',compress_type=zipfile.ZIP_STORED)
        rows.append(f'{filename} {size} {digest} 134217728 {sizes}\n')
    return rows
