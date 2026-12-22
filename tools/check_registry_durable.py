"""Actual registry writer: checked full write/sync/close/atomic replacement faults."""
from pathlib import Path
import audio_probe
from check_virtual_query import function
root=Path(__file__).resolve().parents[1]
native=function((root/'android/host/registry.c').read_text(),'static void write_store_text(')
fixture=r'''
#include <assert.h>
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <io.h>
#include <windows.h>
static char store_path[1200]="build/gen114/parityport/out/host-fixtures/registry-bytes.txt";
static unsigned failure,step;
static void void_log(const char *text,...){(void)text;}
static FILE *open_file(const char *p,const char *mode){assert(step++==0);return failure==1?0:fopen(p,!strcmp(mode,"w")?"wb":mode);}
static size_t write_file(const void *p,size_t n,size_t count,FILE *f){assert(step++==1);return fwrite(p,n,failure==2?count-1:count,f);}
static int flush_file(FILE *f){assert(step++==2);return failure==3?-1:fflush(f);}
static int sync_file(int fd){assert(step++==3);return failure==4?-1:_commit(fd);}
static int close_file(FILE *f){++step;int result=fclose(f);return failure==5?-1:result;}
static int rename_file(const char *from,const char *to){assert(step++==5);if(failure==6)return -1;return MoveFileExA(from,to,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)?0:-1;}
#define fopen open_file
#define fwrite write_file
#define fflush flush_file
#define fsync sync_file
#define fileno _fileno
#define fclose close_file
#define rename rename_file
#define unlink _unlink
/* PRODUCTION */
#undef fopen
#undef fwrite
#undef fflush
#undef fclose
int main(void){
 const char *old="old registry bytes\n",*next="new registry bytes\n";
 for(failure=1;failure<=6;++failure){
  FILE *f=fopen(store_path,"wb");assert(f);assert(fwrite(old,1,strlen(old),f)==strlen(old));assert(!fclose(f));
  step=0;write_store_text(next,strlen(next));char contents[64]={0};f=fopen(store_path,"rb");assert(f);assert(fread(contents,1,sizeof contents-1,f)==strlen(old));assert(!fclose(f));assert(!strcmp(contents,old));
  assert(_access("build/gen114/parityport/out/host-fixtures/registry-bytes.txt.tmp",0));
 }
 failure=0;step=0;write_store_text(next,strlen(next));assert(step==6);
 char contents[64]={0};FILE *f=fopen(store_path,"rb");assert(f);assert(fread(contents,1,sizeof contents-1,f)==strlen(next));assert(!fclose(f));assert(!strcmp(contents,next));
 puts("PASS actual registry writer: full write/flush/fsync/close/rename ordering; all injected failures preserve old bytes");return 0;
}
'''
audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
audio_probe.compile_probe('registry-durable',fixture.replace('/* PRODUCTION */',native),{},compiler_override=audio_probe.CLANG,extra_flags=['/clang:--target=x86_64-pc-windows-msvc'])
