"""Package the isolated ARM64 LS NativeActivity, internal development only."""
from pathlib import Path
import hashlib,json,os,shutil,subprocess,zipfile
ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'build/gen101/ls3'
APK=OUT/'apk'
PACKAGE='org.sims2.lifestoriesdev'
SDK=Path(os.environ.get('ANDROID_SDK',str(Path(os.environ['LOCALAPPDATA'])/'Android/Sdk')))
BT=SDK/'build-tools/37.0.0'
JAVA=Path(os.environ.get('JAVA_HOME','C:/Portable/jdk-24.0.1'))/'bin'
def sha(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()
def run(*args):
    result=subprocess.run([str(a) for a in args],cwd=ROOT,capture_output=True,text=True)
    if result.returncode: raise RuntimeError(result.stdout+result.stderr)
    return result
def main():
    spec=json.loads((ROOT/'config/LifeStories.json').read_text(encoding='utf-8'))
    assert sha(ROOT/spec['file'])==spec['sha256']
    library=OUT/'native/shared/libsimsls.so'
    engine=json.loads((library.parent/'engine.json').read_text(encoding='utf-8'))
    checked=json.loads((OUT/'engine-verification.json').read_text(encoding='utf-8'))
    fixtures=json.loads((OUT/'host-fixtures.json').read_text(encoding='utf-8'))
    assert checked['result']=='PASS' and fixtures['result']=='PASS'
    assert checked['shared_sha256']==sha(library)==engine['sha256']
    assert sha(OUT/'native/module/lifestories-lifted.o')==engine['module_sha256']
    APK.mkdir(exist_ok=True); assets=APK/'assets'; assets.mkdir(exist_ok=True)
    for name in ('SimsLS.exe','ijl15.dll'): shutil.copyfile(ROOT/'generated/lifestories/input'/name,assets/name)
    manifest=APK/'AndroidManifest.xml'
    manifest.write_text(f'''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="{PACKAGE}" android:versionCode="1" android:versionName="0.1-dev">
  <uses-sdk android:minSdkVersion="26" android:targetSdkVersion="32" />
  <uses-permission android:name="android.permission.MANAGE_EXTERNAL_STORAGE" />
  <uses-permission android:name="android.permission.READ_EXTERNAL_STORAGE" />
  <uses-permission android:name="android.permission.WRITE_EXTERNAL_STORAGE" />
  <uses-feature android:glEsVersion="0x00030000" android:required="true" />
  <application android:label="Life Stories (development)" android:hasCode="false" android:debuggable="true" android:extractNativeLibs="true" android:theme="@android:style/Theme.NoTitleBar.Fullscreen">
    <activity android:name="android.app.NativeActivity" android:process=":lifestories" android:exported="true" android:screenOrientation="sensorLandscape" android:configChanges="orientation|screenSize|keyboardHidden|screenLayout|uiMode|smallestScreenSize">
      <meta-data android:name="android.app.lib_name" android:value="simsls" />
      <intent-filter><action android:name="android.intent.action.MAIN" /><category android:name="android.intent.category.LAUNCHER" /></intent-filter>
    </activity>
  </application>
</manifest>
''',encoding='utf-8')
    unsigned=APK/'unsigned.apk'; aligned=APK/'aligned.apk'; apk=APK/'lifestories-dev.apk'
    run(BT/'aapt2.exe','link','-I',SDK/'platforms/android-37.2/android.jar','--manifest',manifest,'-A',assets,'-o',unsigned)
    with zipfile.ZipFile(unsigned,'a',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        archive.write(library,'lib/arm64-v8a/libsimsls.so')
    run(BT/'zipalign.exe','-f','-P','16','4',unsigned,aligned)
    key=APK/'debug.keystore'
    if not key.exists():
        run(JAVA/'keytool.exe','-genkeypair','-keystore',key,'-storepass','android','-keypass','android','-alias','androiddebugkey',
            '-dname','CN=Android Debug,O=Android,C=US','-keyalg','RSA','-keysize','2048','-validity','10000')
    run(JAVA/'java.exe','-jar',BT/'lib/apksigner.jar','sign','--ks',key,'--ks-pass','pass:android','--key-pass','pass:android',
        '--ks-key-alias','androiddebugkey','--v4-signing-enabled','false','--out',apk,aligned)
    verified=run(JAVA/'java.exe','-jar',BT/'lib/apksigner.jar','verify','--verbose',apk)
    (APK/'signature.txt').write_text(verified.stdout+verified.stderr,encoding='utf-8')
    with zipfile.ZipFile(apk) as archive:
        assert archive.read('assets/SimsLS.exe')==(ROOT/spec['file']).read_bytes()
        assert hashlib.sha256(archive.read('assets/ijl15.dll')).hexdigest()=='41d37bfb0a39017497e0aa373dc01f71ac9c5046c75f7cd269bee52112a5f3a1'
        assert archive.read('lib/arm64-v8a/libsimsls.so')==library.read_bytes()
    receipt=dict(package=PACKAGE,process=PACKAGE+':lifestories',abi='arm64-v8a',internal_development_only=True,
        apk=str(apk.relative_to(ROOT)),bytes=apk.stat().st_size,sha256=sha(apk),image_sha256=spec['sha256'],library_sha256=sha(library),
        module_sha256=engine['module_sha256'],host_fixtures_sha256=sha(OUT/'host-fixtures.json'),signature_verified=True)
    (APK/'apk.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8')
    (APK/'lifestories-dev.apk.sha256').write_text(receipt['sha256']+'  lifestories-dev.apk\n',encoding='utf-8')
    print(json.dumps(receipt,indent=2),flush=True)
if __name__=='__main__': main()
