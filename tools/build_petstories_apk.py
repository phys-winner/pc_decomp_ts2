"""Package the isolated ARM64/ARMv7 NativeActivity for internal PS bring-up only.

No launcher/app sources, release artifacts or existing signing keys are used.
These development packages are not user-facing test/release APKs.
Run with the isolated PS Python (-I) because the pinned game image is read.
"""
import argparse,hashlib,json,os,shutil,subprocess,zipfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/android-petstories'
SDK=Path(os.environ.get('ANDROID_SDK',str(Path(os.environ['LOCALAPPDATA'])/'Android/Sdk')))
TOOLS=SDK/'build-tools/37.0.0'
JAVA=Path(os.environ.get('JAVA_HOME','C:/Portable/jdk-24.0.1'))/'bin'
PACKAGE='org.sims2.petstoriesdev'

def run(*args):
    result=subprocess.run([str(a) for a in args],capture_output=True,text=True,cwd=ROOT)
    if result.returncode:
        raise SystemExit(result.stdout+result.stderr)
    return result

def main():
    global OUT
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verification',type=Path,default=ROOT/'build/gen100/ps3/engine-verification.json',
        help='Current PS ELF verification receipt; existing PS3 path remains the default')
    parser.add_argument('--abi',choices=('arm64','arm32','both'),default='arm64')
    parser.add_argument('--arm32-verification',type=Path,help='ARMv7 ELF receipt when packaging both ABIs')
    args=parser.parse_args()
    OUT=ROOT/('build/android-petstories' if args.abi=='arm64' else 'build/android-'+args.abi+'-petstories')
    spec=json.loads((ROOT/'config/PetStories.json').read_text())
    image=ROOT/spec['file']
    assert hashlib.sha256(image.read_bytes()).hexdigest()==spec['sha256']
    selected=('arm64','arm32') if args.abi=='both' else (args.abi,)
    libraries={}
    for abi in selected:
        library=ROOT/('build/'+abi+'-shared-petstories/libsimsps.so')
        receipt=json.loads((library.parent/'engine.json').read_text(encoding='utf-8'))
        assert hashlib.sha256(library.read_bytes()).hexdigest()==receipt['sha256']
        assert receipt['module_sha256']==hashlib.sha256((ROOT/('build/'+abi+'-petstories/petstories-lifted.o')).read_bytes()).hexdigest(),'Relink the shared PS engine first'
        audit=args.arm32_verification if args.abi=='both' and abi=='arm32' else args.verification
        assert audit is not None,'Both ABIs require independent ELF verification receipts'
        verification=json.loads(audit.read_text(encoding='utf-8'))
        assert verification['result']=='PASS' and verification['shared_target']['sha256']==receipt['sha256'],'Verify the current shared ELF before packaging'
        libraries[abi]=dict(file=library,receipt=receipt,android_abi='armeabi-v7a' if abi=='arm32' else 'arm64-v8a')
    receipt=libraries[selected[0]]['receipt']
    OUT.mkdir(parents=True,exist_ok=True)
    assets=OUT/'assets'; assets.mkdir(exist_ok=True)
    shutil.copyfile(image,assets/'SimsPS.exe')
    manifest=OUT/'AndroidManifest.xml'
    manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{PACKAGE}" android:versionCode="1" android:versionName="0.1-dev">
  <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="32" />
  <uses-permission android:name="android.permission.MANAGE_EXTERNAL_STORAGE" />
  <uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE" />
  <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" />
  <uses-feature android:glEsVersion="0x00030000" android:required="true" />
  <application android:label="Pet Stories (development)" android:hasCode="false" android:debuggable="true" android:extractNativeLibs="true" android:theme="@android:style/Theme.NoTitleBar.Fullscreen">
    <activity android:name="android.app.NativeActivity" android:exported="true" android:screenOrientation="sensorLandscape" android:configChanges="orientation|screenSize|keyboardHidden|screenLayout|uiMode|smallestScreenSize">
      <meta-data android:name="android.app.lib_name" android:value="simsps" />
      <intent-filter><action android:name="android.intent.action.MAIN" /><category android:name="android.intent.category.LAUNCHER" /></intent-filter>
    </activity>
  </application>
</manifest>
''',encoding='utf-8')
    unsigned=OUT/'unsigned.apk'; aligned=OUT/'aligned.apk'; apk=OUT/'petstories-dev.apk'
    run(TOOLS/'aapt2.exe','link','-I',SDK/'platforms/android-37.2/android.jar',
        '--manifest',manifest,'-A',assets,'-o',unsigned)
    with zipfile.ZipFile(unsigned,'a',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for item in libraries.values():archive.write(item['file'],'lib/'+item['android_abi']+'/libsimsps.so')
    run(TOOLS/'zipalign.exe','-f','-P','16','4',unsigned,aligned)
    key=ROOT/'build/android-petstories/debug.keystore'
    if not key.is_file():
        run(JAVA/'keytool.exe','-genkeypair','-keystore',key,'-storepass','android','-keypass','android',
            '-alias','androiddebugkey','-dname','CN=Android Debug,O=Android,C=US','-keyalg','RSA','-keysize','2048','-validity','10000')
    signer=TOOLS/'lib/apksigner.jar'
    run(JAVA/'java.exe','-jar',signer,'sign','--ks',key,'--ks-pass','pass:android','--key-pass','pass:android',
        '--ks-key-alias','androiddebugkey','--v4-signing-enabled','false','--out',apk,aligned)
    verified=run(JAVA/'java.exe','-jar',signer,'verify','--verbose',apk)
    (OUT/'signature.txt').write_text(verified.stdout+verified.stderr)
    result=dict(package=PACKAGE,apk=str(apk.relative_to(ROOT)),sha256=hashlib.sha256(apk.read_bytes()).hexdigest(),
        image_sha256=spec['sha256'],library_sha256=receipt['sha256'],module_sha256=receipt['module_sha256'],
        abi='both' if args.abi=='both' else libraries[selected[0]]['android_abi'],internal_development_only=True,
        libraries={abi:dict(library_sha256=item['receipt']['sha256'],module_sha256=item['receipt']['module_sha256'],android_abi=item['android_abi']) for abi,item in libraries.items()})
    (OUT/'apk.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result,indent=2))

if __name__=='__main__': main()
