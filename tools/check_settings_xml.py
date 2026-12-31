"""Run the shared preserving XML writer with real files and injected I/O failures."""
from pathlib import Path
import json,tempfile
import audio_probe
root=Path(__file__).resolve().parents[1]
production=(root/'android/host/settings_xml.c').read_text(encoding='utf-8')
production='\n'.join(line for line in production.splitlines() if not line.startswith('#include "') and line not in ('#include <pthread.h>','#include <unistd.h>'))
header=(root/'android/host/settings_xml.h').read_text(encoding='utf-8')
prelude=r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <io.h>
#include <direct.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <windows.h>
typedef SRWLOCK pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER SRWLOCK_INIT
static int pthread_mutex_lock(pthread_mutex_t *p){AcquireSRWLockExclusive(p);return 0;}
static int pthread_mutex_unlock(pthread_mutex_t *p){ReleaseSRWLockExclusive(p);return 0;}
typedef intptr_t ssize_t;
static int failure;
static int fixture_mkstemp(char *path){if(failure==1)return -1;assert(!_mktemp_s(path,strlen(path)+1));return _open(path,_O_BINARY|_O_RDWR|_O_CREAT|_O_EXCL,_S_IREAD|_S_IWRITE);}
static ssize_t fixture_write(int fd,const void *p,size_t n){assert(n<0x80000000u);if(failure==2)return -1;return _write(fd,p,(unsigned)n);}
static int fixture_sync(int fd){return failure==3?-1:_commit(fd);}
static int fixture_close(int fd){int result=_close(fd);return failure==4?-1:result;}
static int fixture_rename(const char *a,const char *b){if(failure==5)return -1;return MoveFileExA(a,b,MOVEFILE_REPLACE_EXISTING|MOVEFILE_WRITE_THROUGH)?0:-1;}
static int fixture_mkdir(const char *path,int mode){(void)mode;return _mkdir(path);}
static int fixture_link(const char *from,const char *to){
 if(failure==6){FILE *f=fopen(to,"wb");assert(f);assert(fwrite("concurrent",1,10,f)==10);assert(!fclose(f));}
 return CreateHardLinkA(to,from,0)?0:-1;
}
static int fixture_mode(int fd,int mode){(void)fd;(void)mode;return 0;}
#define mkdir fixture_mkdir
#define link fixture_link
#define mkstemp fixture_mkstemp
#define write fixture_write
#define fsync fixture_sync
#define close fixture_close
#define rename fixture_rename
#define fchmod fixture_mode
#define unlink _unlink
'''
harness=r'''
static const char original[]="<?xml version=\"1.0\"?>\r\n<cGZPropertySetString>\r\n"
 "<!-- key=\"s2FrameRateLimit\">9 -->\r\n"
 "<AnyString key=\"untouched\" type=\"opaque\">A &amp; B</AnyString>\r\n"
 "<AnyUint32 title='quoted > attribute' key = 's2FrameRateLimit' type=\"0xeb61e4f7\">30</AnyUint32>\r\n"
 "</cGZPropertySetString>\r\n";
static void put(const char *path,const char *s,size_t n){FILE *f=fopen(path,"wb");assert(f);assert(fwrite(s,1,n,f)==n);assert(!fclose(f));}
static void same(const char *path,const char *s,size_t n){FILE *f=fopen(path,"rb");assert(f);char b[4096];size_t got=fread(b,1,sizeof b,f);assert(!fclose(f));assert(got==n&&!memcmp(b,s,n));}
int main(void){
 const char *path=DIRECTORY "/userProps.xml";put(path,original,sizeof original-1);
 assert(s2_xml_valid(original,sizeof original-1));int value=0;assert(s2_xml_uint(original,"s2FrameRateLimit",&value)&&value==30);
 const s2_xml_change c={"s2FrameRateLimit","AnyUint32","0xeb61e4f7","144"};
 assert(s2_xml_update(path,&c,1));size_t size;char *now=s2_xml_read(path,&size);assert(now);
 assert(strstr(now,"title='quoted > attribute' key = 's2FrameRateLimit' type=\"0xeb61e4f7\">144</AnyUint32>"));
 assert(strstr(now,"<!-- key=\"s2FrameRateLimit\">9 -->\r\n"));
 assert(strstr(now,"<AnyString key=\"untouched\" type=\"opaque\">A &amp; B</AnyString>\r\n"));
 assert(s2_xml_update(path,&c,1));same(path,now,size);free(now);
 const s2_xml_change add={"s2UIScale","AnyUint32","0xeb61e4f7","275"};assert(s2_xml_update(path,&add,1));
 now=s2_xml_read(path,&size);assert(s2_xml_uint(now,"s2UIScale",&value)&&value==275);free(now);
 const s2_xml_change output={"SoundOutputMode","AnyString","0x0b8bea18","stereo"};
 assert(s2_xml_update(path,&output,1));now=s2_xml_read(path,&size);char mode[7];
 assert(s2_xml_string(now,"SoundOutputMode",mode,sizeof mode)&&!strcmp(mode,"stereo"));
 assert(!s2_xml_string(now,"SoundOutputMode",mode,6)&&!s2_xml_string(now,"s2UIScale",mode,sizeof mode));
 assert(!s2_xml_string(now,"untouched",mode,sizeof mode));free(now);
 for(failure=1;failure<=5;++failure){put(path,original,sizeof original-1);assert(!s2_xml_update(path,&c,1));same(path,original,sizeof original-1);}failure=0;
 const char *bad[]={"", "<cGZPropertySetString>","<cGZPropertySetString><a></b></cGZPropertySetString>",
  "<other/>","<cGZPropertySetString/><cGZPropertySetString/>","<cGZPropertySetString a=no/>",
  "<cGZPropertySetString><!-- bad -- comment --></cGZPropertySetString>",
  "<cGZPropertySetString><a>&unknown;</a></cGZPropertySetString>",
  "<!DOCTYPE a><cGZPropertySetString/>","<cGZPropertySetString><?unfinished</cGZPropertySetString>"};
 for(unsigned i=0;i<sizeof bad/sizeof *bad;++i){size_t n=strlen(bad[i]);assert(!s2_xml_valid(bad[i],n));put(path,bad[i],n);assert(!s2_xml_update(path,&c,1));same(path,bad[i],n);}
 const char *invalid[]={
  "<cGZPropertySetString a='1' a='2'/>","<cGZPropertySetString 1a='2'/>","<cGZPropertySetString><-a/></cGZPropertySetString>",
  "<cGZPropertySetString>&#0;</cGZPropertySetString>","<cGZPropertySetString>&#xD800;</cGZPropertySetString>",
  "<cGZPropertySetString>&#1114112;</cGZPropertySetString>","<cGZPropertySetString>&#99999999999999999999999999;</cGZPropertySetString>",
  "<cGZPropertySetString>&#X20;</cGZPropertySetString>","<cGZPropertySetString>]]></cGZPropertySetString>",
  ("<?" "?><cGZPropertySetString/>"),"<?xml?><cGZPropertySetString/>","<?XML version='1.0'?><cGZPropertySetString/>",
  "<?xml version='1.0' version='1.0'?><cGZPropertySetString/>"," <?xml version='1.0'?><cGZPropertySetString/>",
  "<?xml version='1.0' encoding='UTF-16'?><cGZPropertySetString/>",
  "<cGZPropertySetString>\xC0\xAF</cGZPropertySetString>","<cGZPropertySetString>\xED\xA0\x80</cGZPropertySetString>"};
 for(unsigned i=0;i<sizeof invalid/sizeof *invalid;++i){size_t n=strlen(invalid[i]);assert(!s2_xml_valid(invalid[i],n));put(path,invalid[i],n);assert(!s2_xml_update(path,&c,1));same(path,invalid[i],n);}
 const char quoted_root[]="<cGZPropertySetString><!-- </cGZPropertySetString> --><AnyString key='keep'><![CDATA[</cGZPropertySetString>]]></AnyString></cGZPropertySetString>";
 put(path,quoted_root,sizeof quoted_root-1);assert(s2_xml_update(path,&c,1));now=s2_xml_read(path,&size);assert(now&&s2_xml_uint(now,"s2FrameRateLimit",&value)&&value==144);assert(strstr(now,"<!-- </cGZPropertySetString> -->")&&strstr(now,"<![CDATA[</cGZPropertySetString>]]>"));free(now);
 const char nested[]="<cGZPropertySetString><cGZPropertySetString><AnyUint32 key='s2FrameRateLimit'>30</AnyUint32></cGZPropertySetString></cGZPropertySetString>";
 put(path,nested,sizeof nested-1);assert(!s2_xml_update(path,&c,1));same(path,nested,sizeof nested-1);
 const char utf[]="<?xml version='1.0' encoding='utf-8' standalone='yes'?><cGZPropertySetString><AnyString key='keep' title='tab\there'>&#x1F600;\xD0\xB8</AnyString></cGZPropertySetString>";
 put(path,utf,sizeof utf-1);assert(s2_xml_update(path,&c,1));now=s2_xml_read(path,&size);assert(now&&strstr(now,"&#x1F600;\xD0\xB8"));free(now);
 const char *fresh=DIRECTORY "/fresh/nested/userProps.xml";assert(_access(fresh,0));assert(s2_xml_update(fresh,&c,1));now=s2_xml_read(fresh,&size);assert(now&&s2_xml_uint(now,"s2FrameRateLimit",&value)&&value==144);free(now);
 const char *race=DIRECTORY "/race/nested/userProps.xml";assert(_access(race,0));failure=6;assert(!s2_xml_update(race,&c,1));failure=0;same(race,"concurrent",10);
 const char dup[]="<cGZPropertySetString><AnyUint32 key=\"s2FrameRateLimit\">1</AnyUint32><AnyUint32 key=\"s2FrameRateLimit\">2</AnyUint32></cGZPropertySetString>";
 put(path,dup,sizeof dup-1);assert(!s2_xml_update(path,&c,1));same(path,dup,sizeof dup-1);assert(!s2_xml_uint(dup,"s2FrameRateLimit",&value));
 const s2_xml_change startup[]={output,{"snapshotPictureSize","AnyUint32","0xeb61e4f7","3"}};
 const char *conflicts[]={
  "<AnyString key=\"SoundOutputMode\">mono</AnyString><AnyString key=\"SoundOutputMode\">5.1</AnyString>",
  "<AnyUint32 key=\"SoundOutputMode\">1</AnyUint32>"};
 uint32_t skipped;
 for(unsigned i=0;i<2;++i){
  char doc[512];int length=snprintf(doc,sizeof doc,"<cGZPropertySetString>%s<AnyUint32 key=\"snapshotPictureSize\">1</AnyUint32></cGZPropertySetString>",conflicts[i]);
  put(path,doc,length);assert(!s2_xml_update(path,startup,2));same(path,doc,length);
  assert(s2_xml_project(path,startup,2,&skipped)&&skipped==1);
  now=s2_xml_read(path,&size);assert(now&&strstr(now,conflicts[i])&&s2_xml_uint(now,"snapshotPictureSize",&value)&&value==3);free(now);
 }
 put(path,bad[0],strlen(bad[0]));assert(!s2_xml_project(path,startup,2,&skipped));same(path,bad[0],strlen(bad[0]));
 char nonterminated[21];memcpy(nonterminated,"<cGZPropertySetString>",21);assert(!s2_xml_valid(nonterminated,sizeof nonterminated));
 puts("PASS actual shared XML writer: complete/structural read validation, exact unrelated-byte preservation, comments/quoted attributes, 144Hz, insertion, duplicate rejection and five real-I/O failure boundaries");
 return 0;
}
'''
def run(name,prelude,production):
    with tempfile.TemporaryDirectory(prefix='xml-',dir=root/'build/gen114/parityport/out') as folder:
        source='#define DIRECTORY '+json.dumps(folder)+'\n'+prelude+'\n'+header+'\n'+production+'\n'+harness
        audio_probe.ROOT=root/'build/gen114/parityport/out/host-fixtures'
        audio_probe.compile_probe(name,source,{},compiler_override=audio_probe.CLANG,extra_flags=('/clang:--target=x86_64-pc-windows-msvc',))
run('settings-xml',prelude,production)
# Android shared storage (FUSE) rejects RENAME_NOREPLACE with EINVAL: the Linux branch must still create a new
# profile document (O_EXCL claim) and still refuse to replace a document that appears meanwhile (failure 6).
linux=production.replace('#if defined(__linux__) && defined(SYS_renameat2)','#if 1')
assert linux!=production
linux_prelude=prelude.replace('static int fixture_link','__attribute__((unused)) static int fixture_link')+r'''
#define SYS_renameat2 316
#define AT_FDCWD (-100)
static long fixture_syscall(long number,...){(void)number;errno=EINVAL;return -1;}
#define syscall fixture_syscall
static int fixture_open(const char *path,int flags,int mode){
 if(failure==6){FILE *f=fopen(path,"wb");assert(f);assert(fwrite("concurrent",1,10,f)==10);assert(!fclose(f));}
 return _open(path,flags|_O_BINARY,mode?_S_IREAD|_S_IWRITE:0);
}
#undef O_WRONLY
#undef O_CREAT
#undef O_EXCL
#define O_WRONLY _O_WRONLY
#define O_CREAT _O_CREAT
#define O_EXCL _O_EXCL
#define open fixture_open
'''
run('settings-xml-claim',linux_prelude,linux)
