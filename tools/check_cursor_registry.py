"""Production file cursor handles, visibility counter, destruction and limits."""
from pathlib import Path
import audio_probe
from check_virtual_query import function

root=Path(__file__).resolve().parents[1]
text=(root/'android/host/user32.c').read_text(encoding='utf-8')
a=text.index('static pthread_mutex_t cursor_lock')
b=text.index('WINAPI_EXPORT(U32, ShowCursor, 1)',a)
production=text[a:b]
source=r'''
#define _CRT_NONSTDC_NO_WARNINGS
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <io.h>
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
static void pthread_mutex_lock(int *p){assert(!*p);*p=1;}
static void pthread_mutex_unlock(int *p){assert(*p);*p=0;}
typedef struct {uint64_t size;} zm_entry;
static const zm_entry *s2_zip_find(const char *p){(void)p;return NULL;}
static long long s2_zip_read(const zm_entry *e,void *b,size_t n,uint64_t o){(void)e;(void)b;(void)n;(void)o;assert(0);return -1;}
static char *void_path_to_host(const char *p){size_t n=strlen(p)+1;char *r=malloc(n);if(r)memcpy(r,p,n);return r;}
static uint64_t void_monotonic_ns(void){return 123000;}
static uint32_t args[6];
#define ARG(i) args[i]
#define WINAPI_EXPORT(lib,name,n) static uint32_t api_##name(void)
'''+f'#include "{(root/"android/host/cursor_image.h").as_posix()}"\n'+production+'\n'+function(text,'WINAPI_EXPORT(U32, ShowCursor, 1)')+'\n'+function(text,'WINAPI_EXPORT(U32, SetCursor, 1)')+r'''
static void word(unsigned char *p,uint32_t n){p[0]=(unsigned char)n;p[1]=(unsigned char)(n>>8);p[2]=(unsigned char)(n>>16);p[3]=(unsigned char)(n>>24);}
int main(void){
 unsigned char data[74]={0};data[2]=2;data[4]=1;data[6]=2;data[7]=1;word(data+14,52);word(data+18,22);
 word(data+22,40);word(data+26,2);word(data+30,2);data[34]=1;data[36]=32;
 data[65]=255;data[69]=255;
 FILE *f=fopen("cursor-fixture.cur","wb");assert(f&&fwrite(data,1,sizeof data,f)==sizeof data);fclose(f);
 assert(!cursor_load_file("missing-cursor.cur"));
 uint32_t h=cursor_load_file("cursor-fixture.cur");assert(h&&cursor_bytes==8);
 args[0]=h;assert(!api_SetCursor()&&cursor_selected==h);uint32_t rev=cursor_revision;
 assert(api_SetCursor()==h&&cursor_revision==rev); // repeated SetCursor does not restart ANI
 args[0]=0;assert((int32_t)api_ShowCursor()==-1);assert((int32_t)api_ShowCursor()==-2);
 args[0]=1;assert((int32_t)api_ShowCursor()==-1);assert((int32_t)api_ShowCursor()==0);
 assert(cursor_destroy(h)&&!cursor_selected&&!cursor_bytes&&cursor_revision!=rev);
 assert(cursor_destroy(h)); // no double free and no accidental alias
 uint32_t fresh=cursor_load_file("cursor-fixture.cur");assert(fresh&&fresh!=h);
 args[0]=fresh;assert(!api_SetCursor());args[0]=0;assert(api_SetCursor()==fresh&&!cursor_selected);
 assert(cursor_destroy(fresh)&&!cursor_bytes);
 uint32_t handles[256];for(unsigned n=0;n<256;n++){handles[n]=cursor_load_file("cursor-fixture.cur");assert(handles[n]);}
 assert(!cursor_load_file("cursor-fixture.cur"));
 for(unsigned n=0;n<256;n++)assert(cursor_destroy(handles[n]));assert(!cursor_bytes);
 cursor_bytes=16*1024*1024;assert(!cursor_load_file("cursor-fixture.cur"));cursor_bytes=0;
 f=fopen("cursor-fixture.cur","wb");assert(f);fputc(0,f);fclose(f);assert(!cursor_load_file("cursor-fixture.cur"));
 puts("cursor registry: file/malformed/missing, ShowCursor counter, stable SetCursor, destruction/no reuse, bounded slots/bytes: PASS");return 0;
}
'''
audio_probe.compile_probe('cursor-registry',source,{},compiler_override=audio_probe.CLANG,
                         extra_flags=['/clang:--target=x86_64-pc-windows-msvc','/clang:-Wno-unused-function'])
