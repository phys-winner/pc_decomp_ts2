"""Exercise the production GLES probe with a live foreign EGL context and failures."""
import subprocess
import tempfile
from pathlib import Path
from build_game_apk import ROOT, JAVA_HOME


def main():
    sources = {
        'android/content/Context.java': 'package android.content;public class Context {public android.content.pm.PackageManager getPackageManager(){return new android.content.pm.PackageManager();}}',
        'android/content/pm/PackageManager.java': 'package android.content.pm;public class PackageManager {public static final String FEATURE_VULKAN_HARDWARE_VERSION="vulkan";public boolean hasSystemFeature(String s,int v){return false;}}',
        'android/os/Build.java': 'package android.os;public class Build {public static String SOC_MANUFACTURER="test";public static class VERSION {public static int SDK_INT=30;}}',
        'android/util/Log.java': 'package android.util;public class Log {public static int i(String t,String s){return 0;}public static int w(String t,String s){return 0;}}',
        'port/launcher/TextureFormats.java': 'package port.launcher;class TextureFormats {static Long gles(int[] values){return 0L;}}',
        'android/opengl/EGLExt.java': 'package android.opengl;public class EGLExt {public static final int EGL_OPENGL_ES3_BIT_KHR=64;}',
        'android/opengl/GLES30.java': 'package android.opengl;public class GLES30 {public static final int GL_MAJOR_VERSION=1,GL_MINOR_VERSION=2;}',
        'android/opengl/GLES20.java': '''package android.opengl;public class GLES20 {
 public static final int GL_EXTENSIONS=1,GL_RENDERER=2,GL_VENDOR=3,GL_VERSION=4,GL_NUM_COMPRESSED_TEXTURE_FORMATS=5,GL_COMPRESSED_TEXTURE_FORMATS=6,GL_NO_ERROR=0;
 public static String glGetString(int n){if(EGL14.fail.equals("string"))throw new RuntimeException("driver read failed");return "test";}
 public static void glGetIntegerv(int n,int[] a,int o){a[o]=n==GLES30.GL_MAJOR_VERSION?3:n==GLES30.GL_MINOR_VERSION?2:0;}
 public static int glGetError(){return 0;}
}''',
        'android/opengl/EGL14.java': '''package android.opengl;public class EGL14 {
 public static final int EGL_DEFAULT_DISPLAY=0,EGL_DRAW=1,EGL_READ=2,EGL_RENDERABLE_TYPE=3,EGL_SURFACE_TYPE=4,EGL_PBUFFER_BIT=5,EGL_NONE=6,EGL_CONTEXT_CLIENT_VERSION=7,EGL_WIDTH=8,EGL_HEIGHT=9;
 public static final EGLDisplay EGL_NO_DISPLAY=new EGLDisplay(),display=new EGLDisplay();
 public static final EGLContext EGL_NO_CONTEXT=new EGLContext(),foreign=new EGLContext(),probe=new EGLContext();
 public static final EGLSurface EGL_NO_SURFACE=new EGLSurface(),foreignDraw=new EGLSurface(),foreignRead=new EGLSurface(),probeSurface=new EGLSurface();
 public static EGLDisplay currentDisplay;public static EGLContext currentContext;public static EGLSurface draw,read;
 public static int terminated,deletedContexts,deletedSurfaces;public static String fail;
 public static void reset(String failure,boolean occupied){fail=failure;terminated=deletedContexts=deletedSurfaces=0;currentDisplay=occupied?display:EGL_NO_DISPLAY;currentContext=occupied?foreign:EGL_NO_CONTEXT;draw=occupied?foreignDraw:EGL_NO_SURFACE;read=occupied?foreignRead:EGL_NO_SURFACE;}
 public static EGLDisplay eglGetCurrentDisplay(){return currentDisplay;}public static EGLContext eglGetCurrentContext(){return currentContext;}public static EGLSurface eglGetCurrentSurface(int which){return which==EGL_DRAW?draw:read;}
 public static EGLDisplay eglGetDisplay(int n){return display;}public static boolean eglInitialize(EGLDisplay d,int[] a,int o,int[] b,int p){return !fail.equals("initialize");}
 public static boolean eglChooseConfig(EGLDisplay d,int[] a,int o,EGLConfig[] c,int p,int n,int[] out,int q){c[0]=new EGLConfig();out[q]=1;return !fail.equals("config");}
 public static EGLContext eglCreateContext(EGLDisplay d,EGLConfig c,EGLContext old,int[] a,int n){return fail.equals("context")?EGL_NO_CONTEXT:probe;}
 public static EGLSurface eglCreatePbufferSurface(EGLDisplay d,EGLConfig c,int[] a,int n){return fail.equals("surface")?EGL_NO_SURFACE:probeSurface;}
 public static boolean eglMakeCurrent(EGLDisplay d,EGLSurface w,EGLSurface r,EGLContext c){if(c==probe&&fail.equals("current"))return false;currentDisplay=d;currentContext=c;draw=w;read=r;return true;}
 public static boolean eglDestroyContext(EGLDisplay d,EGLContext c){assert c==probe&&c!=currentContext;deletedContexts++;return true;}
 public static boolean eglDestroySurface(EGLDisplay d,EGLSurface s){assert s==probeSurface&&s!=draw&&s!=read;deletedSurfaces++;return true;}
 public static boolean eglTerminate(EGLDisplay d){terminated++;return true;}
}''',
        'port/launcher/CheckGpuProbe.java': '''package port.launcher;import android.opengl.*;public class CheckGpuProbe {
 public static void main(String[] args)throws Exception{
  java.lang.reflect.Constructor<Gpu> make=Gpu.class.getDeclaredConstructor();make.setAccessible(true);
  java.lang.reflect.Method probe=Gpu.class.getDeclaredMethod("probeGles");probe.setAccessible(true);
  for(boolean occupied:new boolean[]{false,true})for(String failure:new String[]{"","initialize","config","context","surface","current","string"}){
   EGL14.reset(failure,occupied);Gpu gpu=make.newInstance();probe.invoke(gpu);
   assert EGL14.terminated==0:failure+" terminated Android's default display";
   assert EGL14.currentContext==(occupied?EGL14.foreign:EGL14.EGL_NO_CONTEXT):failure;
   assert EGL14.draw==(occupied?EGL14.foreignDraw:EGL14.EGL_NO_SURFACE):failure;
   assert EGL14.read==(occupied?EGL14.foreignRead:EGL14.EGL_NO_SURFACE):failure;
   if(occupied)assert EGL14.currentDisplay==EGL14.display;
   assert EGL14.deletedContexts==(failure.equals("initialize")||failure.equals("config")||failure.equals("context")?0:1):failure;
   assert EGL14.deletedSurfaces==(failure.equals("initialize")||failure.equals("config")||failure.equals("surface")?0:1):failure;
  }
  System.out.println("PASS GLES probe preserves a foreign EGL context/draw/read surfaces, owns only temporary objects and never terminates hwui's display (14 paths)");
 }
}''',
    }
    for kind in ('EGLDisplay','EGLContext','EGLSurface','EGLConfig'):
        sources[f'android/opengl/{kind}.java'] = f'package android.opengl;public class {kind} {{}}'
    with tempfile.TemporaryDirectory(prefix='gpu-probe-') as folder:
        out=Path(folder);paths=[]
        for name,body in sources.items():
            path=out/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(body,encoding='utf-8');paths.append(str(path))
        paths.append(str(ROOT/'android/launcher/android/src/port/launcher/Gpu.java'))
        subprocess.run([str(JAVA_HOME/'bin/javac.exe'),'--release','8','-d',str(out),*paths],check=True)
        subprocess.run([str(JAVA_HOME/'bin/java.exe'),'-ea','-cp',str(out),'port.launcher.CheckGpuProbe'],check=True)


if __name__=='__main__':main()
