/* Checked preserving property XML updates shared by every edition. */
#include "settings_xml.h"
#include <ctype.h>
#include <stdint.h>
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#if defined(__linux__)
#include <sys/syscall.h>
#endif
#include <unistd.h>
#define XML_LIMIT (4u*1024u*1024u)
static pthread_mutex_t xml_lock=PTHREAD_MUTEX_INITIALIZER;
static int namestart(unsigned char c){return (c>='a'&&c<='z')||(c>='A'&&c<='Z')||c=='_'||c==':';}
static int namechar(unsigned char c){return namestart(c)||(c>='0'&&c<='9')||c=='-'||c=='.';}
static int xmlspace(unsigned char c){return c==9||c==10||c==13||c==32;}
static int xmlchar(uint32_t c){return c==9||c==10||c==13||(c>=32&&c<=0xD7FF)||(c>=0xE000&&c<=0xFFFD)||(c>=0x10000&&c<=0x10FFFF);}
static int utf8(const unsigned char *p,size_t bytes){
 size_t n=0;while(n<bytes){uint32_t c=p[n++];unsigned left=0;uint32_t minimum=0;
  if(c>=0xC2&&c<=0xDF){c&=31;left=1;minimum=0x80;}
  else if(c>=0xE0&&c<=0xEF){c&=15;left=2;minimum=0x800;}
  else if(c>=0xF0&&c<=0xF4){c&=7;left=3;minimum=0x10000;}
  else if(c>=0x80)return 0;
  if(left>bytes-n)return 0;
  while(left--){unsigned b=p[n++];if((b&0xC0)!=0x80)return 0;c=c*64+(b&63);}
  if(c<minimum||!xmlchar(c))return 0;
 }return 1;
}
static const char *sequence(const char *p,const char *end,const char *needle)
{ size_t n=strlen(needle);for(;end-p>=(ptrdiff_t)n;++p)if(!memcmp(p,needle,n))return p;return 0; }
static int entity(const char **at,const char *end){
 const char *p=*at+1,*first=p;
 if(p<end&&*p=='#'){
  ++p;unsigned base=10;if(p<end&&*p=='x'){base=16;++p;}first=p;uint32_t value=0;
  while(p<end&&*p!=';'){
   unsigned c=(unsigned char)*p,digit=c>='0'&&c<='9'?c-'0':base==16&&c>='a'&&c<='f'?c-'a'+10:base==16&&c>='A'&&c<='F'?c-'A'+10:base;
   if(digit>=base||value>(0x10FFFFu-digit)/base)return 0;value=value*base+digit;++p;
  }
  if(p==first||!xmlchar(value))return 0;
 }else{
  while(p<end&&((*p>='a'&&*p<='z')||(*p>='A'&&*p<='Z')))++p;size_t n=(size_t)(p-first);
  if(!((n==3&&!memcmp(first,"amp",3))||(n==2&&(!memcmp(first,"lt",2)||!memcmp(first,"gt",2)))||
       (n==4&&(!memcmp(first,"quot",4)||!memcmp(first,"apos",4)))))return 0;
 }
 if(p==end||*p!=';')return 0;*at=p+1;return 1;
}
static int declaration(const char *p,const char *end){
 unsigned stage=0;
 while(p<end){
  if(!xmlspace((unsigned char)*p))return 0;while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end)break;
  const char *name=p;while(p<end&&namechar((unsigned char)*p))++p;size_t length=(size_t)(p-name);
  while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||*p++!='=')return 0;
  while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||(*p!='\''&&*p!='"'))return 0;char quote=*p++;const char *value=p;
  while(p<end&&*p!=quote)++p;if(p==end)return 0;size_t bytes=(size_t)(p-value);++p;
  if(stage==0&&length==7&&!memcmp(name,"version",7)&&bytes==3&&!memcmp(value,"1.0",3)){stage=1;continue;}
  if(stage==1&&length==8&&!memcmp(name,"encoding",8)&&bytes==5&&
     (value[0]=='U'||value[0]=='u')&&(value[1]=='T'||value[1]=='t')&&(value[2]=='F'||value[2]=='f')&&value[3]=='-'&&value[4]=='8'){stage=2;continue;}
  if((stage==1||stage==2)&&length==10&&!memcmp(name,"standalone",10)&&((bytes==3&&!memcmp(value,"yes",3))||(bytes==2&&!memcmp(value,"no",2)))){stage=3;continue;}
  return 0;
 }return stage!=0;
}
/* Restricted XML 1.0 property schema: no external entities/DOCTYPE; balanced tags,
 * quoted attributes, one root, bounded depth, valid entity syntax and no NULs. */
int s2_xml_valid(const char *text,size_t bytes)
{
    if(!text||!bytes||bytes>XML_LIMIT||memchr(text,0,bytes)||!utf8((const unsigned char*)text,bytes))return 0;
    const char *p=text,*end=text+bytes;char stack[64][80];unsigned depth=0,roots=0;
    if(bytes>=3&&!memcmp(p,"\xEF\xBB\xBF",3))p+=3;const char *document=p;
    while(p<end){
        if(*p!='<'){
            if(!depth&&!xmlspace((unsigned char)*p))return 0;
            if((unsigned char)*p<32&&!xmlspace((unsigned char)*p))return 0;
            if(end-p>=3&&!memcmp(p,"]]>",3))return 0;
            if(*p=='&'){if(!entity(&p,end))return 0;}else ++p;continue;
        }
        if(end-p>=4&&!memcmp(p,"<!--",4)){const char *close=sequence(p+4,end,"-->");if(!close)return 0;
            const char *bad=sequence(p+4,end,"--");if(bad!=close)return 0;p=close+3;continue;}
        if(end-p>=9&&!memcmp(p,"<![CDATA[",9)){if(!depth)return 0;const char *close=sequence(p+9,end,"]]>");if(!close)return 0;p=close+3;continue;}
        if(end-p>=2&&!memcmp(p,"<?",2)){
            const char *close=sequence(p+2,end,"?>"),*target=p+2;if(!close||target==close||!namestart((unsigned char)*target))return 0;
            const char *last=target;while(last<close&&namechar((unsigned char)*last))++last;
            if(last<close&&!xmlspace((unsigned char)*last))return 0;
            if(last-target==3&&(target[0]=='x'||target[0]=='X')&&(target[1]=='m'||target[1]=='M')&&(target[2]=='l'||target[2]=='L')){
                if(p!=document||memcmp(target,"xml",3)||!declaration(last,close))return 0;
            }
            p=close+2;continue;
        }
        ++p;int closing=p<end&&*p=='/';if(closing)++p;
        const char *start=p;while(p<end&&namechar((unsigned char)*p))++p;size_t n=(size_t)(p-start);
        if(!n||n>=sizeof stack[0]||!namestart((unsigned char)*start))return 0;
        if(closing){while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||*p!='>'||!depth||strlen(stack[depth-1])!=n||memcmp(stack[depth-1],start,n))return 0;--depth;++p;continue;}
        if(!depth){if(roots++||n!=20||memcmp(start,"cGZPropertySetString",20))return 0;}
        if(depth==64)return 0;memcpy(stack[depth],start,n);stack[depth][n]=0;
        int self=0;const char *attributes[64];size_t attribute_lengths[64];unsigned attribute_count=0;
        while(p<end){
            int space=xmlspace((unsigned char)*p);while(p<end&&xmlspace((unsigned char)*p))++p;
            if(p==end)return 0;if(*p=='>'){++p;break;}
            if(*p=='/'&&p+1<end&&p[1]=='>'){p+=2;self=1;break;}
            if(!space||!namestart((unsigned char)*p))return 0;const char *attribute=p;while(p<end&&namechar((unsigned char)*p))++p;size_t attribute_length=(size_t)(p-attribute);
            if(attribute_count==64)return 0;
            for(unsigned a=0;a<attribute_count;++a)if(attribute_lengths[a]==attribute_length&&!memcmp(attributes[a],attribute,attribute_length))return 0;
            attributes[attribute_count]=attribute;attribute_lengths[attribute_count++]=attribute_length;
            while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||*p++!='=')return 0;
            while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||(*p!='\''&&*p!='"'))return 0;char quote=*p++;
            while(p<end&&*p!=quote){if(*p=='<')return 0;if(*p=='&'){if(!entity(&p,end))return 0;}else ++p;}
            if(p==end)return 0;++p;
        }
        if(p==end&&end[-1]!='>')return 0;if(!self)++depth;
    }
    return roots==1&&!depth;
}
char *s2_xml_read(const char *path,size_t *bytes)
{
    FILE *f=fopen(path,"rb");if(!f)return 0;
    if(fseek(f,0,SEEK_END)){fclose(f);return 0;}long n=ftell(f);
    if(n<=0||(unsigned long)n>XML_LIMIT||fseek(f,0,SEEK_SET)){fclose(f);return 0;}
    char *text=malloc((size_t)n+1);if(!text){fclose(f);return 0;}
    size_t got=fread(text,1,(size_t)n,f);int ok=got==(size_t)n&&!ferror(f);if(fclose(f))ok=0;text[got]=0;
    if(!ok||!s2_xml_valid(text,got)){free(text);return 0;}if(bytes)*bytes=got;return text;
}
static const char *tag_end(const char *p)
{
    char quote=0;for(;*p;++p){if(quote){if(*p==quote)quote=0;}
        else if(*p=='\''||*p=='"')quote=*p;else if(*p=='>')return p;}
    return 0;
}
static int attribute(const char *tag,const char *end,const char *wanted,const char **value,size_t *length)
{
    const char *p=tag+1;while(p<end&&namechar((unsigned char)*p))++p;int found=0;
    while(p<end){
        while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||*p=='/')break;
        const char *name=p;while(p<end&&namechar((unsigned char)*p))++p;size_t n=(size_t)(p-name);
        while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||*p++!='=')return -1;
        while(p<end&&xmlspace((unsigned char)*p))++p;if(p==end||(*p!='\''&&*p!='"'))return -1;char quote=*p++;
        const char *start=p;while(p<end&&*p!=quote)++p;if(p==end)return -1;
        if(n==strlen(wanted)&&!memcmp(name,wanted,n)){
            if(found||memchr(start,'&',(size_t)(p-start)))return -1;
            found=1;*value=start;*length=(size_t)(p-start);
        }++p;
    }return found;
}
/* Walk validated markup, excluding comments/CDATA/PI from property and root lookup. */
static const char *markup(const char *p){
 while((p=strchr(p,'<'))){
  if(!strncmp(p,"<!--",4)){p=strstr(p+4,"-->")+3;continue;}
  if(!strncmp(p,"<![CDATA[",9)){p=strstr(p+9,"]]>")+3;continue;}
  if(!strncmp(p,"<?",2)){p=strstr(p+2,"?>")+2;continue;}
  return p;
 }return 0;
}
static const char *root_close(const char *text){
 const char *p=text;unsigned depth=0;
 while((p=markup(p))){const char *end=tag_end(p);if(!end)return 0;
  if(p[1]=='/'){if(!depth)return 0;if(!--depth)return p;}
  else if(end==p||end[-1]!='/')++depth;
  p=end+1;
 }return 0;
}
static int property(const char *text,const char *name,const char *element,const char **start,const char **finish){
 const char *p=text;int found=0;unsigned depth=0;
 while((p=markup(p))){
  const char *end=tag_end(p);if(!end)return -1;
  if(p[1]=='/'){if(!depth)return -1;--depth;}
  else{
   const char *key=0;size_t length=0;int status=attribute(p,end,"key",&key,&length);if(status<0)return -1;
   if(status&&length==strlen(name)&&!memcmp(key,name,length)){
    size_t n=strlen(element);if(depth!=1||found||strncmp(p+1,element,n)||!xmlspace((unsigned char)p[n+1]))return -1;
    *start=end+1;*finish=strchr(*start,'<');
    if(!*finish||(*finish)[1]!='/'||strncmp(*finish+2,element,n)||(*finish)[n+2]!='>')return -1;
    found=1;
   }
   if(end==p||end[-1]!='/')++depth;
  }p=end+1;
 }return found;
}

int s2_xml_uint(const char *text,const char *name,int *out)
{
    if(!text||!s2_xml_valid(text,strlen(text)))return 0;
    const char *start=0,*finish=0;if(property(text,name,"AnyUint32",&start,&finish)!=1)return 0;
    char *end;errno=0;long value=strtol(start,&end,10);if(end==start||errno||value<0||value>INT_MAX)return 0;
    while(end<finish&&xmlspace((unsigned char)*end))++end;if(end!=finish)return 0;
    *out=(int)value;return 1;
}
int s2_xml_uint32(const char *text,const char *name,uint32_t *out)
{
    if(!text||!out||!s2_xml_valid(text,strlen(text)))return 0;
    const char *start=0,*finish=0;if(property(text,name,"AnyUint32",&start,&finish)!=1)return 0;
    while(start<finish&&xmlspace((unsigned char)*start))++start;
    while(finish>start&&xmlspace((unsigned char)finish[-1]))--finish;
    if(start==finish)return 0;
    uint32_t value=0;
    for(const char *p=start;p<finish;++p){
        if(*p<'0'||*p>'9')return 0;
        unsigned digit=(unsigned)(*p-'0');
        if(value>(UINT32_MAX-digit)/10u)return 0;
        value=value*10u+digit;
    }
    *out=value;return 1;
}
/* Plain, short enum tokens only. Do not interpret XML entities as options. */
int s2_xml_string(const char *text,const char *name,char *out,size_t capacity)
{
    if(!text||!out||!s2_xml_valid(text,strlen(text)))return 0;
    const char *start=0,*finish=0;if(property(text,name,"AnyString",&start,&finish)!=1)return 0;
    size_t n=(size_t)(finish-start);
    if(!n||n>=capacity||memchr(start,'&',n))return 0;
    memcpy(out,start,n);out[n]=0;return 1;
}
int s2_xml_bool(const char *text,const char *name,int *out)
{
    if(!text||!s2_xml_valid(text,strlen(text)))return 0;
    const char *start=0,*finish=0;if(property(text,name,"AnyBoolean",&start,&finish)!=1)return 0;
    while(start<finish&&xmlspace((unsigned char)*start))++start;
    while(finish>start&&xmlspace((unsigned char)finish[-1]))--finish;
    if(finish-start==4&&!memcmp(start,"true",4)){*out=1;return 1;}
    if(finish-start==5&&!memcmp(start,"false",5)){*out=0;return 1;}
    return 0;
}
static char *change(char *text,const s2_xml_change *c)
{
    if(!c||!c->name||!c->element||!c->type||!c->value||strpbrk(c->value,"<&")||strlen(c->name)>79)return 0;
    const char *start=0,*finish=0;int found=property(text,c->name,c->element,&start,&finish);if(found<0)return 0;
    size_t size=strlen(text),value=strlen(c->value),head,tail;char line[400];
    if(found){head=(size_t)(start-text);tail=size-(size_t)(finish-text);}
    else {
        finish=root_close(text);if(!finish)return 0;
        int n=snprintf(line,sizeof line,"  <%s key=\"%s\" type=\"%s\">%s</%s>\n",c->element,c->name,c->type,c->value,c->element);
        if(n<0||(size_t)n>=sizeof line)return 0;head=(size_t)(finish-text);tail=size-head;value=(size_t)n;
    }
    if(head+value+tail>XML_LIMIT)return 0;char *out=malloc(head+value+tail+1);if(!out)return 0;
    memcpy(out,text,head);memcpy(out+head,found?c->value:line,value);memcpy(out+head+value,finish,tail+1);return out;
}
static int parent_directories(const char *path){
 char directory[1504];snprintf(directory,sizeof directory,"%s",path);
 for(char *p=directory+1;*p;++p){
  if(*p!='/')continue;
  *p=0;int ok=!mkdir(directory,0700)||errno==EEXIST;*p='/';if(!ok)return 0;
 }
 return 1;
}
/* Publishing a brand-new document must never replace a file created meanwhile.
 * Linux renameat2 is atomic on the actual Android path; unsupported filesystems
 * fail closed. POSIX link gives the same no-clobber contract in host fixtures. */
#if defined(__linux__) && defined(SYS_renameat2)
static int publish_claim(const char *temporary,const char *path){
 /* The shared-storage (FUSE) mounts of Android reject RENAME_NOREPLACE with EINVAL, so a brand-new
  * profile document could never be created there. O_EXCL claims the name atomically instead. */
 int fd=open(path,O_WRONLY|O_CREAT|O_EXCL,0600);if(fd<0)return 0;
 if(close(fd)){unlink(path);return 0;}
 if(!rename(temporary,path))return 1;
 unlink(path);return 0;
}
static int publish_new(const char *temporary,const char *path){
 if(syscall(SYS_renameat2,AT_FDCWD,temporary,AT_FDCWD,path,1u)==0)return 1; /* RENAME_NOREPLACE */
 return (errno==EINVAL||errno==ENOSYS||errno==EOPNOTSUPP)&&publish_claim(temporary,path);
}
#else
static int publish_new(const char *temporary,const char *path){return !link(temporary,path);}
#endif
static int update_locked(const char *path,const s2_xml_change *changes,size_t count,
                         char *snapshot,size_t snapshot_bytes,int use_snapshot,uint32_t *skipped)
{
    if(!path||!changes||!count||strlen(path)>1500){if(use_snapshot)free(snapshot);return 0;}
    size_t bytes=snapshot_bytes;char *before=use_snapshot?snapshot:s2_xml_read(path,&bytes),*after=0;int ok=0,creating=0;
    if(!before){
        struct stat existing;if(!stat(path,&existing)||errno!=ENOENT||!parent_directories(path))goto done;
        static const char empty[]="<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n<cGZPropertySetString>\n</cGZPropertySetString>\n";
        bytes=sizeof empty-1;before=malloc(bytes+1);if(!before)goto done;memcpy(before,empty,bytes+1);creating=1;
    }after=malloc(bytes+1);if(!after)goto done;memcpy(after,before,bytes+1);
    for(size_t i=0;i<count;++i){
        const s2_xml_change *c=changes+i;
        const char *start,*finish;
        if(skipped&&c->name&&c->element&&property(before,c->name,c->element,&start,&finish)<0){
            *skipped|=UINT32_C(1)<<i;
            continue;
        }
        char *next=change(after,c);if(!next)goto done;
        free(after);after=next;
    }
    size_t length=strlen(after);if(!s2_xml_valid(after,length))goto done;
    if(bytes==length&&!memcmp(before,after,bytes)){ok=1;goto done;}
    char temporary[1560];snprintf(temporary,sizeof temporary,"%s.native-XXXXXX",path);
    int fd=mkstemp(temporary);if(fd<0)goto done;
    struct stat mode;if(!stat(path,&mode))fchmod(fd,mode.st_mode&0777);
    size_t written=0;while(written<length){ssize_t n=write(fd,after+written,length-written);if(n<0&&errno==EINTR)continue;if(n<=0)break;written+=(size_t)n;}
    int ready=written==length&&!fsync(fd);if(close(fd))ready=0;
    /* A second writer must not be overwritten from an earlier snapshot. */
    if(creating){if(ready)ok=publish_new(temporary,path);unlink(temporary);}
    else{
        size_t current_bytes=0;char *current=ready?s2_xml_read(path,&current_bytes):0;
        ready=ready&&current&&current_bytes==bytes&&!memcmp(current,before,bytes);free(current);
        if(ready)ok=!rename(temporary,path);
        if(!ok)unlink(temporary);
    }
done:
    free(after);free(before);return ok;
}
int s2_xml_update(const char *path,const s2_xml_change *changes,size_t count)
{
    pthread_mutex_lock(&xml_lock);
    int ok=update_locked(path,changes,count,0,0,0,0);
    pthread_mutex_unlock(&xml_lock);
    return ok;
}
int s2_xml_project(const char *path,const s2_xml_change *changes,size_t count,uint32_t *skipped)
{
    if(!skipped||count>32)return 0;
    *skipped=0;
    pthread_mutex_lock(&xml_lock);
    int ok=update_locked(path,changes,count,0,0,0,skipped);
    pthread_mutex_unlock(&xml_lock);
    return ok;
}
int s2_xml_update_uint32_or(const char *path,const char *name,const char *type,uint32_t value)
{
    if(!path||!name||!type||strlen(path)>1500)return 0;
    pthread_mutex_lock(&xml_lock);
    size_t bytes=0;char *text=s2_xml_read(path,&bytes);uint32_t previous=0;
    if(text)s2_xml_uint32(text,name,&previous);
    value|=previous;
    char number[11];snprintf(number,sizeof number,"%u",(unsigned)value);
    const s2_xml_change change={name,"AnyUint32",type,number};
    int ok=update_locked(path,&change,1,text,bytes,1,0);
    pthread_mutex_unlock(&xml_lock);
    return ok;
}
