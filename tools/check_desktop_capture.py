"""Check the desktop-only capture helper against a real Mesa EGL/GLES pbuffer."""
import os,shutil,subprocess,tempfile
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=r'''
#define _GNU_SOURCE
#include <EGL/egl.h>
#include <GLES3/gl3.h>
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
static void request(void){FILE*f=fopen(getenv("S2_DESKTOP_SHOT_REQUEST"),"wb");assert(f);assert(!fclose(f));}
static void state(GLenum name,GLint expected){GLint v=-1;glGetIntegerv(name,&v);assert(v==expected);}
int main(void){
 EGLDisplay d=eglGetDisplay(EGL_DEFAULT_DISPLAY);assert(d!=EGL_NO_DISPLAY);assert(eglInitialize(d,0,0));
 const EGLint attrs[]={EGL_SURFACE_TYPE,EGL_PBUFFER_BIT,EGL_RENDERABLE_TYPE,EGL_OPENGL_ES3_BIT,EGL_RED_SIZE,8,EGL_GREEN_SIZE,8,EGL_BLUE_SIZE,8,EGL_ALPHA_SIZE,8,EGL_NONE};
 EGLConfig cfg;EGLint n=0;assert(eglChooseConfig(d,attrs,&cfg,1,&n)&&n==1);assert(eglBindAPI(EGL_OPENGL_ES_API));
 const EGLint ca[]={EGL_CONTEXT_CLIENT_VERSION,3,EGL_NONE},pa[]={EGL_WIDTH,4,EGL_HEIGHT,4,EGL_NONE};
 EGLContext c=eglCreateContext(d,cfg,EGL_NO_CONTEXT,ca);assert(c!=EGL_NO_CONTEXT);
 EGLSurface s=eglCreatePbufferSurface(d,cfg,pa);assert(s!=EGL_NO_SURFACE);assert(eglMakeCurrent(d,s,s,c));
 glEnable(GL_SCISSOR_TEST);
 for(int y=0;y<2;y++)for(int x=0;x<2;x++){
  glScissor(x*2,y*2,2,2);glClearColor(y?(x?1:0):(x?0:1),x?1:0,y?1:0,1);glClear(GL_COLOR_BUFFER_BIT);
 }
 glDisable(GL_SCISSOR_TEST);glReadBuffer(GL_NONE);
 GLuint fb,tex,pbo,vao;glGenFramebuffers(1,&fb);glBindFramebuffer(GL_FRAMEBUFFER,fb);
 glGenTextures(1,&tex);glActiveTexture(GL_TEXTURE3);glBindTexture(GL_TEXTURE_2D,tex);
 glTexStorage2D(GL_TEXTURE_2D,1,GL_RGBA8,4,4);glFramebufferTexture2D(GL_FRAMEBUFFER,GL_COLOR_ATTACHMENT0,GL_TEXTURE_2D,tex,0);
 assert(glCheckFramebufferStatus(GL_FRAMEBUFFER)==GL_FRAMEBUFFER_COMPLETE);glReadBuffer(GL_COLOR_ATTACHMENT0);
 glGenBuffers(1,&pbo);glBindBuffer(GL_PIXEL_PACK_BUFFER,pbo);glBufferData(GL_PIXEL_PACK_BUFFER,4096,0,GL_STREAM_READ);
 glPixelStorei(GL_PACK_ALIGNMENT,8);glPixelStorei(GL_PACK_ROW_LENGTH,9);glPixelStorei(GL_PACK_SKIP_PIXELS,2);glPixelStorei(GL_PACK_SKIP_ROWS,3);
 glGenVertexArrays(1,&vao);glBindVertexArray(vao);assert(glGetError()==GL_NO_ERROR);
 assert(eglSwapBuffers(d,s));assert(access(getenv("S2_DESKTOP_SHOT"),F_OK)!=0);
 request();assert(eglSwapBuffers(d,s));assert(access(getenv("S2_DESKTOP_SHOT_REQUEST"),F_OK)!=0);
 state(GL_READ_FRAMEBUFFER_BINDING,fb);state(GL_DRAW_FRAMEBUFFER_BINDING,fb);state(GL_READ_BUFFER,GL_COLOR_ATTACHMENT0);
 state(GL_PIXEL_PACK_BUFFER_BINDING,pbo);state(GL_PACK_ALIGNMENT,8);state(GL_PACK_ROW_LENGTH,9);
 state(GL_PACK_SKIP_PIXELS,2);state(GL_PACK_SKIP_ROWS,3);state(GL_VERTEX_ARRAY_BINDING,vao);
 state(GL_ACTIVE_TEXTURE,GL_TEXTURE3);state(GL_TEXTURE_BINDING_2D,tex);
 glBindFramebuffer(GL_READ_FRAMEBUFFER,0);state(GL_READ_BUFFER,GL_NONE);glBindFramebuffer(GL_READ_FRAMEBUFFER,fb);
 assert(glGetError()==GL_NO_ERROR);
 unsigned char before[128],after[128];FILE*f=fopen(getenv("S2_DESKTOP_SHOT"),"rb");assert(f);
 size_t count=fread(before,1,sizeof before,f);assert(!ferror(f)&&!fclose(f));assert(count==59&&memcmp(before,"P6\n4 4\n255\n",11)==0);
 for(int y=0;y<4;y++)for(int x=0;x<4;x++){
  unsigned char*px=before+11+(y*4+x)*3;int top=y<2,right=x>=2;
  assert(px[0]==(top?(right?255:0):(right?0:255)));assert(px[1]==(right?255:0));assert(px[2]==(top?255:0));
 }
 glEnable(0xFFFFFFFFu);request();assert(eglSwapBuffers(d,s));
 f=fopen(getenv("S2_DESKTOP_SHOT"),"rb");assert(f);assert(fread(after,1,sizeof after,f)==count);assert(!fclose(f));assert(!memcmp(before,after,count));
 assert(!setenv("S2_DESKTOP_SHOT","/nonexistent-capture-directory/frame.ppm",1));request();assert(eglSwapBuffers(d,s));
 assert(glGetError()==GL_NO_ERROR);assert(eglMakeCurrent(d,EGL_NO_SURFACE,EGL_NO_SURFACE,EGL_NO_CONTEXT));
 assert(eglDestroySurface(d,s));assert(eglDestroyContext(d,c));assert(eglTerminate(d));
 puts("PASS real EGL capture: request gate, pixels/orientation, GL state, atomic failure and pending-error handling");
 return 0;
}
'''

def main():
    if os.name!='posix':raise SystemExit('Run in Linux/WSL with Mesa EGL/GLES development libraries')
    cc=shutil.which('clang-18') or shutil.which('clang')
    if not cc:raise SystemExit('Clang is required for the EGL fixture')
    with tempfile.TemporaryDirectory(prefix='s2-capture-') as temp:
        out=Path(temp);fixture=out/'fixture.c';fixture.write_text(FIXTURE)
        lib=out/'capture.so';exe=out/'fixture'
        subprocess.run([cc,'-shared','-fPIC','-O2','-Wall','-Wextra','-Werror',str(ROOT/'tools/desktop/capture.c'),'-o',str(lib),'-ldl','-pthread','-lEGL','-lGLESv2'],check=True)
        subprocess.run([cc,'-O2','-Wall','-Wextra','-Werror',str(fixture),'-o',str(exe),'-lEGL','-lGLESv2'],check=True)
        env=dict(os.environ,EGL_PLATFORM='surfaceless',LIBGL_ALWAYS_SOFTWARE='1',LD_PRELOAD=str(lib),S2_DESKTOP_SHOT=str(out/'frame.ppm'),S2_DESKTOP_SHOT_REQUEST=str(out/'frame.request'))
        subprocess.run([str(exe)],env=env,check=True)

if __name__=='__main__':main()
