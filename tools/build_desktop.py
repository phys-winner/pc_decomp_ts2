"""Build the production port as a Linux x86-64 GLES test executable, without adb.

Run in Linux/WSL: python3 tools/build_desktop.py
Needs clang, libegl1-mesa-dev, libgles2-mesa-dev, glslang-dev and zlib1g-dev.
Only build/desktop is written; Android object caches and original game files stay intact.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor,as_completed
import hashlib,json,os,platform,shutil,subprocess,sys,time
from pathlib import Path
import build_android as B
import common_functions as common

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--jobs',type=int,default=4)
    p.add_argument('--opt',choices=('1','2'),default='1')
    p.add_argument('--castaway-opt',choices=('0','1','2'),help='override only protected Castaway code for diagnostic builds')
    p.add_argument('--host-only',action='store_true',help='verify the normal-build receipt and reuse generated objects')
    a=p.parse_args()
    if platform.system()!='Linux' or platform.machine()!='x86_64':
        p.error('use x86-64 Linux/WSL; Android builds use build_android.py')
    if not 1<=a.jobs<=32:p.error('--jobs must be 1..32')
    os.chdir(B.ROOT)
    B.OUT=B.ROOT/'build/desktop';B.RENDER_GEN=B.OUT/'gen';B.OUT.mkdir(parents=True,exist_ok=True)
    subprocess.run([sys.executable,str(B.ROOT/'tools/lift_castaway_resolver.py'),
                    '--output',str(B.OUT/'castaway-resolver')],check=True)
    B.CLANG=Path(shutil.which('clang') or shutil.which('clang-18') or '/missing/clang')
    B.CLANGXX=Path(shutil.which('clang++') or shutil.which('clang++-18') or '/missing/clang++')
    for compiler in (B.CLANG,B.CLANGXX):
        if not compiler.is_file():p.error('install clang')
    # JNI declarations are platform-neutral; only this header is taken from the Android toolchain.
    jni=Path('/usr/lib/jvm/default-java/include/jni.h')
    if not jni.exists():
        header='AppData/Local/Android/Sdk/ndk/27.2.12479018/toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/include/jni.h'
        jni=next(iter(sorted(Path('/mnt/c/Users').glob('*/'+header))),jni)
    include=B.OUT/'include';include.mkdir(exist_ok=True)
    shutil.copyfile(jni,include/'jni.h')
    base=['-D_GNU_SOURCE','-DVOID_DESKTOP_TEST','-DVOID_HAS_CASTAWAY','-fno-strict-aliasing',
          '-fwrapv','-ffp-contract=off','-fno-math-errno','-fvisibility=hidden','-ffunction-sections',
          '-fdata-sections','-fPIC','-g1','-fno-omit-frame-pointer','-msse4.1',
          '-Itools/desktop/include','-I'+str(include),'-Iandroid/runtime','-Iandroid/host']
    B.GENERATED_FLAGS=base+['-O'+a.opt,'-w','-DRECOMP_GENERATED_CODE','-DRECOMP_LOCAL_REGS','-DRECOMP_PLAIN_MEMORY']
    builtins=B.render_builtins()
    headers=list((B.ROOT/'android').rglob('*.h'))+list((B.ROOT/'tools/desktop/include').rglob('*.h'))+[include/'jni.h',builtins]
    digest=hashlib.sha256(''.join(B.sha_file(h) for h in sorted(headers)).encode()).hexdigest()
    compilers={str(c):B.sha_file(c) for c in (B.CLANG,B.CLANGXX)}
    cache_path=B.OUT/'objects.json'
    cache=json.loads(cache_path.read_text()) if cache_path.exists() else {}
    objects=[]
    def job(source,flags):
        obj=B.OUT/'obj'/source.relative_to(B.ROOT).with_suffix('.o')
        compiler=B.CLANGXX if source.suffix=='.cpp' else B.CLANG
        fragments=[builtins] if source.name=='s2r_shaderlib.c' else B.included_fragments(source)
        fp=hashlib.sha256(json.dumps([B.sha_file(source),digest,compilers[str(compiler)],flags,
                                    [(str(f),B.sha_file(f)) for f in fragments]]).encode()).hexdigest()
        return source,obj,flags,fp
    def compile_group(jobs):
        started=time.monotonic();counts={'compiled':0,'reused':0};failures=[]
        with ThreadPoolExecutor(max_workers=a.jobs) as pool:
            pending={pool.submit(B.compile_one,*j,cache):j for j in jobs}
            for f in as_completed(pending):
                try:rel,status,elapsed,entry=f.result()
                except RuntimeError as error:
                    failures.append(str(error));print(str(error),flush=True);continue
                counts[status]+=1;cache[rel]=entry
                if sum(counts.values())%25==0:
                    print('progress',sum(counts.values()),'/',len(jobs),counts,int(time.monotonic()-started),'s',flush=True)
                    cache_path.write_text(json.dumps(cache,indent=1))
        cache_path.write_text(json.dumps(cache,indent=1));objects.extend(j[1] for j in jobs)
        print('phase',counts,int(time.monotonic()-started),'s',flush=True)
        if failures:raise SystemExit('Desktop compilation failed: '+str(len(failures))+' source(s)')
    host_flags=base+['-O2','-std=gnu11','-Wno-macro-redefined','-Wno-unused-function','-Wno-unused-variable','-DRECOMP_TRACE']
    jobs=[job(B.castaway_resolver_source(s),host_flags+(['-O'+(a.castaway_opt or a.opt)] if s.name=='castaway_resolver.c' else [])) for s in B.host_sources()]
    jobs += [job(B.ROOT/B.MOJO_DIR/n,base+[f for f in B.MOJO_FLAGS if f.startswith('-D')]+['-O2','-w','-I'+B.MOJO_DIR]) for n in B.MOJO_SOURCES]
    jobs += [job(s,host_flags+['-I'+str(B.RENDER_GEN),'-I'+B.MOJO_DIR]) for s in sorted(B.RENDER_DIR.glob('*.c')) if s.name not in ('s2r_vulkan.c','s2r_vkdriver.c')]
    jobs += [job(B.ROOT/'tools/desktop/platform.c',host_flags),job(B.RENDER_DIR/'s2r_glslang.cpp',
             base+['-O2','-std=c++17','-fno-exceptions','-fno-rtti','-I/usr/include/glslang'])]
    compile_group(jobs)
    # Use the Android builder's exact native overrides, protected routes, patches and register localization.
    runtime_headers=[B.ROOT/'android/runtime'/name for name in ('recomp_types.h','recomp_sse_ext.h')]
    context=common.generation_context(B.ROOT,compilers[str(B.CLANG)],B.MODULE_IMAGES,B.NATIVE_OVERRIDES,
                                      runtime_headers+sorted((B.ROOT/'android/host').glob('*.h')))
    if a.host_only:
        common.require_host_only(B.OUT,root=B.ROOT,flags=B.GENERATED_FLAGS,runtime_headers=runtime_headers,profile=None,
                                 generated_paths=B.generated_sources(),context=context,cache=cache)
        receipt=json.loads((B.OUT/common.RECEIPT_NAME).read_text())
        objects.extend(B.ROOT/row['object'] for row in receipt['compiled_objects'])
        print('PASS desktop host-only: original sources, outlined bodies, context and object hashes match',flush=True)
    else:
        records=[]
        for i,origin in enumerate(B.generated_sources()):
            source,extra=B.override_source(origin,local_xmm=True)
            flags=B.GENERATED_FLAGS+extra
            records.append({'origin':origin,'generated':origin,'source':source,'obj':job(source,flags)[1],
                            'flags':flags,'digest':digest,'module':'dispatch' if origin.name=='recomp_dispatch.c' else origin.parent.name[:-4]})
            if (i+1)%50==0:print('prepared',i+1,flush=True)
        outlined=common.outline_staged(records,out_dir=B.OUT,generated_flags=B.GENERATED_FLAGS,
                                      runtime_headers=runtime_headers,native_overrides=B.NATIVE_OVERRIDES,
                                      root=B.ROOT,context=context)
        print(outlined.log,flush=True)
        jobs=[(record['source'],record['obj'],record['flags'],job(record['source'],record['flags'])[3]) for record in outlined.records]
        if outlined.common_source:
            j=job(outlined.common_source,B.GENERATED_FLAGS)
            jobs.append((j[0],outlined.common_object,j[2],j[3]))
        compile_group(sorted(jobs,key=lambda j:-j[0].stat().st_size))
        common.commit_objects(outlined.receipt,jobs,cache,B.ROOT)
        common.write_receipt(B.OUT/common.RECEIPT_NAME,outlined.receipt)
    native=B.resource_enumeration_source(local_xmm=True)
    if native:compile_group([job(native,B.GENERATED_FLAGS)])
    response=B.OUT/'link.rsp';response.write_text('\n'.join('"'+str(o)+'"' for o in objects))
    output=B.OUT/'sims2-desktop'
    libs=subprocess.check_output(['pkg-config','--libs','glslang','SPIRV-Tools'],text=True).split()
    pending=output.with_name(output.name+'.new-'+str(os.getpid()))
    subprocess.run([str(B.CLANGXX),'@'+str(response),'-Wl,--gc-sections','-Wl,--no-undefined','-o',str(pending),
                    '-pthread','-lm','-lz','-ldl','-lEGL','-lGLESv2','-lSPIRV',*libs],check=True)
    os.replace(pending,output)
    print('Desktop executable:',output,flush=True)

if __name__=='__main__':main()
