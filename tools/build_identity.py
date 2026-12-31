"""One manifest/capture identity for native, package and local build drivers."""
import json
import os
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET
import hashlib

ANDROID = '{http://schemas.android.com/apk/res/android}'
SOURCE_FOLDERS=('android','tools','config','patches','generated','build/pgo')


def read(root, with_commit=True):
    root = Path(root)
    manifest = ET.fromstring((root/'android/app/AndroidManifest.xml').read_bytes())
    result = dict(version_code=int(manifest.attrib[ANDROID+'versionCode']),
                  version_name=manifest.attrib[ANDROID+'versionName'])
    if result['version_code'] <= 0 or not result['version_name']:
        raise ValueError('Invalid manifest build identity')
    if with_commit:
        capture = root/'build/capture-commit.json'
        if capture.is_file() and ((root/'SNAPSHOT.json').is_file() or not (root/'.git').exists()):
            result['commit'] = json.loads(capture.read_bytes())['commit']
        elif not (root/'.git').exists() and os.environ.get('PORT_BUILD_COMMIT'):
            result['commit'] = os.environ['PORT_BUILD_COMMIT']
        else:
            commit = subprocess.check_output(['git','rev-parse','--short=8','HEAD'],cwd=root,text=True).strip()
            dirty = subprocess.check_output(['git','status','--porcelain','--untracked-files=no'],cwd=root,text=True).strip()
            result['commit'] = commit+('-dirty' if dirty else '')
    return result


def check(root, code=None, name=None):
    result = read(root)
    if code is not None and result['version_code'] != int(code):
        raise ValueError(f'Manifest code {result["version_code"]}, expected {code}')
    if name is not None and result['version_name'] != name:
        raise ValueError(f'Manifest name {result["version_name"]}, expected {name}')
    return result


def prepare_launcher(launcher, root, *args):
    """Use capture identity even when Git discovers a parent checkout."""
    identity=read(root)
    original=launcher.git_commit
    launcher.git_commit=lambda folder: identity['commit']
    try:
        return launcher.prepare(*args)
    finally:
        launcher.git_commit=original


def source_manifest(root):
    root=Path(root);rows={}
    for folder in SOURCE_FOLDERS:
        for parent,dirs,names in os.walk(root/folder):
            dirs[:]=[d for d in dirs if d not in {'__pycache__','.git','build','out','.gradle'}]
            for name in names:
                path=Path(parent)/name
                if path.suffix in ('.pyc','.pyo','.tmp'):continue
                before=path.stat()
                with path.open('rb') as stream:digest=hashlib.file_digest(stream,'sha256').hexdigest()
                after=path.stat()
                if (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
                    raise ValueError('Source writer active during freeze: '+str(path.relative_to(root)))
                rows[path.relative_to(root).as_posix()]=digest
    return rows


def verify_frozen(root,path):
    expected=json.loads(Path(path).read_bytes())
    actual=source_manifest(root)
    if actual!=expected['files'] or read(root)!=expected['identity']:
        changed=sorted(n for n in set(actual)|set(expected['files']) if actual.get(n)!=expected['files'].get(n))
        raise ValueError('Final sources changed after freeze: '+', '.join(changed[:8]))
    return len(actual)


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--root',type=Path,default=Path(__file__).resolve().parents[1])
    parser.add_argument('--code',type=int)
    parser.add_argument('--name')
    args = parser.parse_args()
    print(json.dumps(check(args.root,args.code,args.name),sort_keys=True))
