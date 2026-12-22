"""Versioned APK native dependency graphs. No fixed common-library count or edition set."""
import hashlib
import json
from pathlib import Path
import re

NAME=re.compile(r'lib[A-Za-z0-9_+.-]+\.so\Z')
EDITION=re.compile(r'[a-z][a-z0-9_-]*\Z')
SYSTEM={'libc.so','libm.so','libdl.so','liblog.so','libandroid.so','libEGL.so','libGLESv2.so',
        'libGLESv3.so','libOpenSLES.so','libaaudio.so','libz.so','libvulkan.so','libstdc++.so'}

def add_arguments(parser):
    for abi in ('arm64','arm32'):
        parser.add_argument('--native-graph-'+abi,type=Path,
                            help='Additional shared module spec (format=1 JSON, arbitrary dependency/edition sets)')

def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def elf_info(path,abi):
    from elftools.elf.elffile import ELFFile
    with Path(path).open('rb') as f:
        e=ELFFile(f)
        if e['e_type']!='ET_DYN' or not e.little_endian or e.elfclass!=(32 if abi=='arm32' else 64) or e['e_machine']!=('EM_ARM' if abi=='arm32' else 'EM_AARCH64'):
            raise ValueError(f'Native graph ABI mismatch: {path}')
        tags=list(e.get_section_by_name('.dynamic').iter_tags())
        needed=[t.needed for t in tags if t.entry.d_tag=='DT_NEEDED']
        soname=next((t.soname for t in tags if t.entry.d_tag=='DT_SONAME'),None)
        runpath=next((t.runpath for t in tags if t.entry.d_tag=='DT_RUNPATH'),'')
        if (any(t.entry.d_tag=='DT_TEXTREL' or t.entry.d_tag=='DT_FLAGS' and t.entry.d_val&4 for t in tags)
                or any(t['p_type']=='PT_TLS' for t in e.iter_segments())
                or any(s['sh_type']=='SHT_RELR' or s.name=='.relr.dyn' for s in e.iter_sections())):
            raise ValueError(f'Native graph needs API26-compatible PIC/emulated TLS: {path}')
        if any(not NAME.fullmatch(n) for n in needed):raise ValueError('Unsafe DT_NEEDED name')
    return dict(needed=needed,soname=soname,runpath=runpath)

def dependencies(root):
    """Only a matching owned build receipt can automatically enable a graph."""
    file=Path(root).with_name(Path(root).name+'.dependencies.json')
    if not file.exists():file=Path(root).parent/'native-dependencies.json'
    if not file.exists():return []
    receipt=json.loads(file.read_text(encoding='utf-8'))
    if file.name=='native-dependencies.json' and receipt.get('root')!=Path(root).name:return []
    if receipt.get('format')!=1 or receipt.get('root')!=Path(root).name:raise ValueError('Invalid native dependency receipt')
    if receipt.get('root_sha256')!=sha(root):
        # A normal rebuild over an opt-in output may leave an older receipt.
        return []
    result=[]
    for row in receipt.get('modules',[]):
        p=Path(row['path']);p=p if p.is_absolute() else file.parent/p
        if row.get('sha256') and sha(p)!=row['sha256']:raise ValueError('Shared module changed since engine link')
        result.append(dict(row,path=p.resolve()))
    return result

def discover(roots,abi,extra=None,required=False):
    """roots maps any edition identifier to a real engine. Returns None for legacy packaging."""
    modules={};declared_sets={}
    def add(row):
        p=Path(row['path']).resolve();name=row.get('name',p.name)
        if not isinstance(name,str) or not NAME.fullmatch(name) or not p.is_file():raise ValueError(f'Invalid native graph module: {name}')
        existing=modules.get(name)
        if existing and sha(existing['path'])!=sha(p):raise ValueError(f'Conflicting native graph module {name}')
        contract=row.get('contract',existing['contract'] if existing else 'native-v1')
        if not isinstance(contract,str) or not re.fullmatch('[A-Za-z0-9_.:+-]{1,128}',contract):raise ValueError('Invalid native contract')
        if existing and existing['contract']!=contract:raise ValueError('Conflicting native graph contract '+name)
        modules[name]=dict(path=p,name=name,contract=contract,input_sha256=sha(p))
        if row.get('editions') is not None:
            editions=row['editions']
            if not isinstance(editions,list) or not all(isinstance(e,str) and EDITION.fullmatch(e) for e in editions):raise ValueError('Invalid native edition set')
            if name in declared_sets and declared_sets[name]!=set(editions):raise ValueError('Conflicting native edition set '+name)
            declared_sets[name]=set(editions)
    for p in set(map(Path,roots.values())):
        for row in dependencies(p):add(row)
    if extra:
        spec=extra if isinstance(extra,dict) else json.loads(Path(extra).read_text(encoding='utf-8'))
        if spec.get('format')!=1:raise ValueError('Unsupported native graph input format')
        for row in spec['modules']:
            row=dict(row);p=Path(row['path']);row['path']=p if p.is_absolute() else (Path.cwd() if isinstance(extra,dict) else Path(extra).parent)/p;add(row)
    if not modules and not required:
        # Never silently package a graph-dependent root as an old monolith.
        for p in set(map(Path,roots.values())):
            missing=set(elf_info(p,abi)['needed'])-SYSTEM
            if missing:raise ValueError(f'Missing native dependency inputs for {p.name}: {sorted(missing)}')
        return None
    root_names={}
    for edition,p in roots.items():
        if not EDITION.fullmatch(edition):raise ValueError('Invalid native graph edition')
        add(dict(path=p));root_names[edition]=Path(p).name
    for name,row in modules.items():
        info=elf_info(row['path'],abi)
        if info['soname'] not in (None,name):raise ValueError(f'Wrong SONAME for {name}')
        unknown=set(info['needed'])-SYSTEM-set(modules)
        if unknown:raise ValueError(f'{name}: missing native graph dependencies {sorted(unknown)}')
        row['depends']=[n for n in info['needed'] if n in modules]
        row['soname']=info['soname'] or ''
        if row['depends'] and not any(p in info['runpath'].split(':') for p in ('${ORIGIN}','$ORIGIN')):
            raise ValueError(f'{name}: asset-extracted dependencies require ORIGIN RUNPATH')
    graph=dict(format=1,abi='armeabi-v7a' if abi=='arm32' else 'arm64-v8a',roots=root_names,modules=modules)
    used=set()
    for edition,name in root_names.items():
        members=closure(graph,name);used.update(members)
        for module in members:
            if module in declared_sets and edition not in declared_sets[module]:
                raise ValueError(f'{module} is required by {edition}, outside its declared edition set (merged roots share dependencies)')
    graph['modules']={n:modules[n] for n in sorted(used)}
    return graph

def closure(graph,root):
    done=[];active=set()
    def visit(name):
        if name in active:raise ValueError('Native graph dependency cycle')
        if name in done:return
        if name not in graph['modules']:raise ValueError('Missing native graph dependency '+name)
        active.add(name)
        for child in graph['modules'][name]['depends']:visit(child)
        active.remove(name);done.append(name)
    visit(root);return done

def encode(graph,payloads):
    """Canonical ASCII, also parsed by the Android-free NativeGraph.java core."""
    lines=['format=1','abi='+graph['abi'],'modules='+','.join(sorted(graph['modules']))]
    for edition,name in sorted(graph['roots'].items()):lines.append('root.'+edition+'='+name)
    for name,row in sorted(graph['modules'].items()):
        size,digest,chunk,streams=payloads[name]
        values=dict(bytes=str(size),sha256=digest,chunk=str(chunk),streams=streams,
                    depends=','.join(row['depends']),contract=row['contract'],soname=row.get('soname',name))
        for key,value in sorted(values.items()):
            if any(c not in 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.,:+-$' for c in value):
                raise ValueError('Non-ASCII/unsafe native graph value')
            lines.append('module.'+name+'.'+key+'='+value)
    data=('\n'.join(lines)+'\n').encode('ascii')
    return data,hashlib.sha256(data).hexdigest()

def parse(data):
    """Strict counterpart used by release/APK checks and host tests."""
    if len(data)>1<<20 or any(b<32 and b!=10 or b>126 for b in data):raise ValueError('Native graph size/encoding')
    fields={}
    for line in data.decode('ascii').splitlines():
        if not line:continue
        key,sep,value=line.partition('=')
        if not sep or key in fields:raise ValueError('Invalid/duplicate native graph key')
        fields[key]=value
    if fields.get('format')!='1' or fields.get('abi') not in ('arm64-v8a','armeabi-v7a'):raise ValueError('Native graph version/ABI')
    names=fields.get('modules','').split(',')
    if len(set(names))!=len(names) or not all(NAME.fullmatch(n) for n in names):raise ValueError('Native graph names')
    graph=dict(format=1,abi=fields['abi'],roots={},modules={})
    expected={'format','abi','modules'}
    for key,value in fields.items():
        if key.startswith('root.'):
            if not EDITION.fullmatch(key[5:]) or value not in names:raise ValueError('Native graph root')
            graph['roots'][key[5:]]=value;expected.add(key)
    if not graph['roots']:raise ValueError('Native graph has no roots')
    for name in names:
        prefix='module.'+name+'.';keys=('bytes','sha256','chunk','streams','depends','contract','soname')
        if any(prefix+k not in fields for k in keys):raise ValueError('Missing native graph field')
        row={k:fields[prefix+k] for k in keys};expected.update(prefix+k for k in keys)
        row['bytes']=int(row['bytes']);row['chunk']=int(row['chunk'])
        row['depends']=row['depends'].split(',') if row['depends'] else []
        sizes=[int(x) for x in row['streams'].split(',')]
        if not 0<row['bytes']<=9223372036854775807 or not re.fullmatch('[a-f0-9]{64}',row['sha256']) or not 0<row['chunk']<=2147483647 or not sizes or any(not 0<n<=2147483647 for n in sizes) or len(sizes)>256 or not (len(sizes)-1)*row['chunk']<row['bytes']<=len(sizes)*row['chunk']:
            raise ValueError('Native graph payload dimensions')
        if len(set(row['depends']))!=len(row['depends']):raise ValueError('Duplicate dependency')
        if not re.fullmatch('[A-Za-z0-9_.:+-]{1,128}',row['contract']):raise ValueError('Native contract')
        if row['soname'] not in ('',name):raise ValueError('Native SONAME')
        if graph['abi']=='armeabi-v7a' and row['bytes']>2147483647:raise ValueError('ARMv7 native file too large')
        graph['modules'][name]=row
    if set(fields)!=expected:raise ValueError('Unknown native graph fields')
    for name in names:closure(graph,name)
    return graph

def has_manifest(archive,prefix):
    names=[name for name in archive.namelist() if name.startswith(prefix)]
    if len(names)!=len(set(names)):raise ValueError('Duplicate native APK entries')
    manifest=prefix+'graph.properties' in names
    marker=prefix+'graph.required' in names
    if manifest!=marker:raise ValueError('Incomplete APK native graph manifest/marker')
    return manifest

def check_archive(archive,abi,prefix,output,validate_chunks):
    """Verify every graph payload, its XZ geometry and real ELF dependency closure."""
    import shutil
    name=prefix+'graph.properties'
    if not has_manifest(archive,prefix):return None
    encoded=archive.read(name);model=parse(encoded)
    generation=hashlib.sha256(encoded).hexdigest()
    if archive.read(prefix+'graph.required')!=(generation+'\n').encode('ascii'):raise ValueError('APK native graph completion marker')
    if model['abi']!=('armeabi-v7a' if abi=='arm32' else 'arm64-v8a'):raise ValueError('APK graph ABI')
    rows=[line.split() for line in archive.read(prefix+'index.txt').decode('ascii').splitlines()]
    if any(len(row)!=5 for row in rows) or len({row[0] for row in rows})!=len(rows):raise ValueError('APK native index rows')
    if {row[0] for row in rows}!=set(model['modules']):raise ValueError('APK native index/graph module mismatch')
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    for filename,size,digest,chunk,sizes in rows:
        record=model['modules'][filename]
        if [size,digest,chunk,sizes]!=[str(record['bytes']),record['sha256'],str(record['chunk']),record['streams']]:
            raise ValueError('APK native index/graph metadata mismatch')
        asset=prefix+filename+'.xz'
        import zipfile
        if archive.getinfo(asset).compress_type!=zipfile.ZIP_STORED:raise ValueError('Native payload must be stored for mmap decoder')
        packed=output/'payload.xz';unpacked=output/filename
        with archive.open(asset) as source,packed.open('wb') as destination:shutil.copyfileobj(source,destination,1<<20)
        try:
            validate_chunks(packed,unpacked,int(size),int(chunk),list(map(int,sizes.split(','))),abi)
            if unpacked.stat().st_size!=int(size) or sha(unpacked)!=digest:raise ValueError('APK native payload hash/size mismatch')
            info=elf_info(unpacked,abi)
            if record['contract']=='simssupport-v1':
                import shader_support
                shader_support.audit(None,unpacked)
            if record['contract']=='simshost-files-v1':
                import host_services
                host_services.audit(unpacked)
            if (info['soname'] or '')!=record['soname']:raise ValueError('APK native SONAME')
            dependencies=[n for n in info['needed'] if n in model['modules']]
            if set(dependencies)!=set(record['depends']) or set(info['needed'])-SYSTEM-set(model['modules']):raise ValueError('APK ELF/graph dependency mismatch')
            if dependencies and not any(p in info['runpath'].split(':') for p in ('$ORIGIN','${ORIGIN}')):raise ValueError('APK native RUNPATH')
        finally:
            packed.unlink(missing_ok=True);unpacked.unlink(missing_ok=True)
    model['generation']=generation
    return model

def audit_symbols(libraries,abi,ndk):
    """Resolve required dynamic imports against the selected load group and API26 stubs.
    State-importing common libraries are checked together with their root, never alone.
    """
    from elftools.elf.elffile import ELFFile
    definitions=set();imports={};system=set();exports={}
    def symbols(path):
        with Path(path).open('rb') as stream:
            elf=ELFFile(stream);table=elf.get_section_by_name('.dynsym')
            defined=set();required=set();weak=set()
            if table:
                for symbol in table.iter_symbols():
                    if not symbol.name:continue
                    if symbol['st_shndx']=='SHN_UNDEF':
                        (weak if symbol['st_info']['bind']=='STB_WEAK' else required).add(symbol.name)
                    elif symbol['st_info']['bind'] in ('STB_GLOBAL','STB_WEAK') and symbol['st_other']['visibility'] in ('STV_DEFAULT','STV_PROTECTED'):
                        defined.add(symbol.name)
            tags=elf.get_section_by_name('.dynamic')
            needed=[tag.needed for tag in tags.iter_tags() if tag.entry.d_tag=='DT_NEEDED'] if tags else []
        return defined,required,weak,needed
    for path in libraries:
        defined,required,weak,needed=symbols(path)
        definitions.update(defined);imports[Path(path).name]=(required,weak);exports[Path(path).name]=sorted(defined)
        system.update(set(needed)&SYSTEM)
    triple='arm-linux-androideabi' if abi=='arm32' else 'aarch64-linux-android'
    directory=Path(ndk)/'toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/lib'/triple/'26'
    for name in sorted(system):
        path=directory/name
        if not path.is_file():raise ValueError('Missing API26 symbol audit stub '+name)
        definitions.update(symbols(path)[0])
    unresolved={name:sorted(required-definitions) for name,(required,weak) in imports.items() if required-definitions}
    if unresolved:raise ValueError('Unresolved load-group dynamic imports: '+str(unresolved))
    return dict(exports=exports,required_imports={name:sorted(pair[0]) for name,pair in imports.items()},system_stubs=sorted(system),unresolved={})

def write_archive(archive,prefix,manifest,generation,payloads,packed_modules):
    """The single graph asset writer used by four-edition packaging and its fixtures."""
    import zipfile
    model=parse(manifest)
    if hashlib.sha256(manifest).hexdigest()!=generation:raise ValueError('Native graph generation mismatch')
    if set(payloads)!=set(model['modules']) or set(packed_modules)!=set(payloads):raise ValueError('Native graph payload set')
    rows=[]
    for name in sorted(packed_modules):
        size,digest,chunk,sizes=payloads[name];module=model['modules'][name]
        if [size,digest,chunk,sizes]!=[module['bytes'],module['sha256'],module['chunk'],module['streams']]:raise ValueError('Native graph payload metadata')
        if Path(packed_modules[name]).stat().st_size!=sum(map(int,sizes.split(','))):raise ValueError('Native graph packed size changed')
        archive.write(packed_modules[name],prefix+name+'.xz',compress_type=zipfile.ZIP_STORED)
        rows.append(f'{name} {size} {digest} {chunk} {sizes}\n')
    archive.writestr(prefix+'index.txt',''.join(rows))
    archive.writestr(prefix+'graph.properties',manifest)
    archive.writestr(prefix+'graph.required',generation+'\n')
