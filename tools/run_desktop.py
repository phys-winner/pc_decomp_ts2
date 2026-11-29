"""Run the production Linux test engine without a phone in an isolated QA profile.

python3 tools/run_desktop.py --game '/mnt/c/Games/The Sims 2/Castaway Stories'
Append native script commands to the printed per-run live file: click x y 0,
key 1B (Escape, hexadecimal key code), or quit. Coordinates use the logged
logical game size. With --capture, create frame.request for a new frame.ppm.
"""
import argparse,hashlib,os,platform,zipfile,shutil,subprocess,tempfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]

def unpack_runtime(archive,cache):
    digest=hashlib.sha256(archive.read_bytes()).hexdigest()
    target=cache/digest
    marker=target/'.ready'
    if marker.is_file() and marker.read_text()==digest:return target
    with zipfile.ZipFile(archive) as z:
        names=z.namelist()
        if len(names)!=len(set(names)) or sum(i.file_size for i in z.infolist())>512<<20:
            raise ValueError('Invalid runtime archive')
        for info in z.infolist():
            path=Path(info.filename)
            if '\\' in info.filename or path.is_absolute() or '..' in path.parts or (info.external_attr>>16)&0o170000==0o120000:
                raise ValueError('Invalid runtime path: '+info.filename)
        if z.testzip() is not None:raise ValueError('Runtime ZIP CRC failed')
        target.mkdir(parents=True,exist_ok=True)
        z.extractall(target)
    marker.write_text(digest)
    return target

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--game',type=Path,required=True)
    p.add_argument('--edition',choices=('castaway','legacy'),default='castaway')
    p.add_argument('--runtime',type=Path,default=ROOT/'build/android-game/assets/runtime.zip')
    p.add_argument('--data',type=Path)
    p.add_argument('--screen',default='1280x720')
    p.add_argument('--language',help='game language name, for example russian or english')
    p.add_argument('--script',type=Path)
    p.add_argument('--selftest',action='store_true')
    p.add_argument('--capture',action='store_true',help='capture the pbuffer when frame.request is created')
    a=p.parse_args()
    if platform.system()!='Linux' or platform.machine()!='x86_64':p.error('run in x86-64 Linux/WSL')
    executable=ROOT/'build/desktop/sims2-desktop'
    if not executable.is_file():p.error('first run python3 tools/build_desktop.py')
    game=a.game.resolve()
    if not game.is_dir() or not (game/'TSData' if a.edition=='castaway' else game/'EP9/TSData').is_dir():
        p.error('game must name the installed edition directory')
    data=(a.data or ROOT/'build/desktop'/('userdata-qa-desktop-'+a.edition)).resolve()
    if not data.name.startswith('userdata-qa-') or not data.name[12:] or data.is_relative_to(game):
        p.error('use a separate userdata-qa-* directory outside the game files')
    try:
        w,h=map(int,a.screen.lower().split('x'))
        if not 320<=w<=8192 or not 240<=h<=8192:raise ValueError()
    except ValueError:p.error('--screen must be WxH in 320..8192 by 240..8192')
    images=unpack_runtime(a.runtime.resolve(),ROOT/'build/desktop/runtime')
    data.mkdir(parents=True,exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=data,prefix='live-',suffix='.txt',delete=False) as file:
        live=Path(file.name)
    env=dict(os.environ,EGL_PLATFORM='surfaceless',LIBGL_ALWAYS_SOFTWARE='1',PORT_DISTRIBUTION=a.edition,
             PORT_RENDERER='gles',PORT_OPTION_ADAPTIVE_UI='1',S2_SCREEN=f'{w}x{h}',VOID_INPUT_LIVE=str(live))
    if a.language:
        env.pop('S2_STEAM_LANGUAGE',None)
        env['S2_LANGUAGE']=a.language
    if a.script:env['VOID_INPUT']=str(a.script.resolve())
    if a.capture:
        compiler=shutil.which('clang') or shutil.which('clang-18')
        if not compiler:p.error('install clang for the capture helper')
        library=ROOT/'build/desktop/libcapture.so'
        subprocess.run([compiler,'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',
                        str(ROOT/'tools/desktop/capture.c'),'-o',str(library),'-ldl','-pthread','-lEGL','-lGLESv2'],check=True)
        env['LD_PRELOAD']=str(library)+(' '+env['LD_PRELOAD'] if env.get('LD_PRELOAD') else '')
        env['S2_DESKTOP_SHOT']=str(data/'frame.ppm')
        env['S2_DESKTOP_SHOT_REQUEST']=str(data/'frame.request')
        print('Frame request:',env['S2_DESKTOP_SHOT_REQUEST'],'\nFrame:',env['S2_DESKTOP_SHOT'],flush=True)
    args=[str(executable),'--edition',a.edition,'--game',str(game),'--data',str(data),'--images',str(images)]
    if a.selftest:args.append('--selftest')
    print('Desktop QA profile:',data,'\nLive commands:',live,'\nRuntime:',images,flush=True)
    os.execve(executable,args,env)

if __name__=='__main__':main()
