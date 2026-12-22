/* Actual runtime bindings and registry transaction in all four editions. */
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdatomic.h>
static unsigned char memory[0x1000000];
#define GPTR(a) (memory+((uint32_t)(a)&0xFFFFFF))
#define MEM32(a) (*(uint32_t*)GPTR(a))
#define MEM8(a) (*GPTR(a))
static int void_vm_readable(uint32_t p,uint32_t n){return p&&n<=0x1000000u-(p&0xFFFFFFu);}
static void original(void){}
static void (*void_dispatch_find(uint32_t p))(void){return p?original:0;}
static uint32_t void_galloc(uint32_t size){assert(size==517);return 0xD0000;}
static void void_gfree(uint32_t address){assert(address==0xD0000);}
static uint16_t void_cp1252_to_u16(uint8_t c){return c;}
static size_t void_utf8_encode(uint32_t c,char *out){assert(c<128);*out=(char)c;return 1;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t object,unsigned count,const uint32_t *args);
/* INSERT PRODUCTION */
static unsigned calls,references,executed,valid=1,reject_execute,change_during_help;
static int guard(void *scope){assert(scope==&valid);return valid;}
static uint32_t void_call_guest_this(uint32_t fn,uint32_t object,unsigned count,const uint32_t *args){
    const s2_cheat_binding *b=s2_cheat_registry_binding();++calls;
    if(fn==b->text_begin+16){assert(object==0x3000&&count==3&&args[0]==0x2A4915EA&&args[1]==0x4A490E00);MEM32(args[2])=0x4000;++references;return 1;}
    if(fn==b->text_begin+32){assert(object==0x4000&&!count&&references);return --references;}
    if(fn==b->execute){assert(object==0x4000&&count==1&&references);++executed;return !reject_execute;}
    if(fn==b->parser){assert(object==0x4000&&!count&&references);return 0x5000;}
    if(fn==b->text_begin+48){assert(object==0x5000&&!count);return 1;}
    if(fn==b->text_begin+64){assert(object==0x5000&&count==1&&!args[0]);return 0x6000;}
    if(fn==b->text_begin+80){assert(object==0x6000&&!count);return 0x8000;}
    if(fn==b->text_begin+96){assert(object==0x6000&&count==1&&!args[0]);if(change_during_help)valid=0;return 0x8100;}
    assert(0);return 0;
}
static void free_rows(char **rows,unsigned count){while(count)free(rows[--count]);free(rows);}
int main(void){
    const char *names[]={"legacy","castaway","petstories","lifestories"};
    for(unsigned edition=0;edition<4;++edition){
        assert(!_putenv_s("PORT_DISTRIBUTION",names[edition]));const s2_cheat_binding *b=s2_cheat_registry_binding();
        memset(memory,0,sizeof memory);MEM32(b->service)=0x3000;MEM32(0x3000)=0x3100;MEM32(0x3114)=b->text_begin+16;
        MEM32(0x4000)=b->interface_table;MEM32(b->interface_table+8)=b->text_begin+32;
        MEM32(0x5000)=0x5100;MEM32(0x51A0)=b->text_begin+48;MEM32(0x51A4)=b->text_begin+64;
        MEM32(0x6000)=0x6100;MEM32(0x6114)=b->text_begin+80;MEM32(0x6118)=b->text_begin+96;
        strcpy((char*)GPTR(0x8000),"help");strcpy((char*)GPTR(0x8100),"Original help");
        char **rows=0;unsigned count=0;valid=1;references=0;executed=0;
        assert(s2_cheat_registry_run(b,"",&rows,&count,guard,&valid)==S2_SLIDER_CHANGED&&count==1&&!references);
        assert(!strcmp(rows[0],"help\tOriginal help"));free_rows(rows,count);rows=0;count=0;
        assert(s2_cheat_registry_run(b,"boolProp testingCheatsEnabled true",&rows,&count,guard,&valid)==S2_SLIDER_CHANGED&&s2_cheat_testing_enabled()&&executed==1&&!references);
        reject_execute=1;assert(s2_cheat_registry_run(b,"boolProp testingCheatsEnabled false",&rows,&count,guard,&valid)==S2_SLIDER_REJECTED&&s2_cheat_testing_enabled());
        reject_execute=0;assert(s2_cheat_registry_run(b,"boolProp testingCheatsEnabled false",&rows,&count,guard,&valid)==S2_SLIDER_CHANGED&&!s2_cheat_testing_enabled()&&!references);
        valid=0;unsigned before=calls;assert(s2_cheat_registry_run(b,"help",&rows,&count,guard,&valid)==S2_SLIDER_REJECTED&&calls==before);
        valid=1;change_during_help=1;
        unsigned result=s2_cheat_registry_run(b,"",&rows,&count,guard,&valid);assert(!references&&!valid);free_rows(rows,count);rows=0;count=0;
        assert(result==S2_SLIDER_CANCELLED);change_during_help=0;valid=1;
        printf("PASS %s actual cheat binding: registry, original help, execute result, testing-shift publication, owner rejection, balanced QI\n",names[edition]);
    }
    return 0;
}
