"""Exercise the actual Legacy Extender initialization and shared fallback projection."""
import argparse,json
from pathlib import Path
import audio_probe
from check_virtual_query import function

ROOT=Path(__file__).resolve().parents[1]
def main():
    ap=argparse.ArgumentParser();ap.add_argument('--scratch',type=Path,default=ROOT/'build/check-extender-native')
    args=ap.parse_args();args.scratch.mkdir(parents=True,exist_ok=True);audio_probe.ROOT=args.scratch.resolve()
    native=(ROOT/'android/host/sims2_extender.c').read_text(encoding='utf-8')
    state=native[native.index('unsigned s2_extender_flags;'):native.index('const char *s2_extender_download_name(')]
    header=(ROOT/'android/host/sims2_extender.h').read_text(encoding='utf-8')
    prelude=r'''
#include <assert.h>
#include <ctype.h>
#include <errno.h>
#include <limits.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#define strcasecmp _stricmp
#define S_ISREG(m) (((m)&_S_IFMT)==_S_IFREG)
static int void_verbose,shared,calls,affinity;
static double s2_setting_extender(const char *key,double fallback){
 ++calls;if(!shared)return fallback;
 if(!strcmp(key,"camera.enabled"))return 1;
 if(!strcmp(key,"camera.x"))return -1.2345678901234567;
 if(!strcmp(key,"camera.y"))return -0.0;
 if(!strcmp(key,"shadow_quality"))return 3;
 if(!strcmp(key,"imposter_quality"))return 2;
 assert(!strcmp(key,"ocean_reflections"));return 1;
}
static int s2_setting_read(const char *key,int fallback){assert(!strcmp(key,"singleCore"));return fallback;}
static void limit_to_one_cpu(void){++affinity;}
static void void_log(const char *format,...){(void)format;}
'''
    production=header+state+'\n'.join(function(native,s) for s in (
        'static int regular_file(', 'static char *trim(', 'static int boolean(', 'static int number(',
        'static void read_option(', 'static void read_ini(', 'void s2_extender_init('))
    profile=args.scratch.resolve()/'extender-profile';profile.mkdir(exist_ok=True)
    harness=r'''
int main(void){
 assert(!_putenv_s("PORT_OPTION_TS2_EXTENDER","0"));shared=1;s2_extender_init(PROFILE);
 assert(!enabled&&!calls&&!s2_extender_flags&&orbit_x==1&&orbit_y==1);
 FILE *file=fopen(INI,"wb");assert(file);fputs("[Sims 3 Camera]\nEnabled=false\nXSensitivity=-16\nYSensitivity=16\n[Enhancements]\nShadowQuality=1\nImposterQuality=1\n[Legacy]\nOceanReflections=false\n",file);assert(!fclose(file));
 assert(!_putenv_s("PORT_OPTION_TS2_EXTENDER","1"));s2_extender_init(PROFILE);
 assert(enabled&&calls==6&&orbit_camera==1&&orbit_x==-1.2345678901234567&&signbit(orbit_y)&&orbit_y==0);
 assert(shadow_quality==3&&imposter_quality==2&&(s2_extender_flags&S2_EXTENDER_OCEAN)&&!affinity);
 shared=0;s2_extender_init(PROFILE);
 assert(calls==12&&!orbit_camera&&orbit_x==-16&&orbit_y==16&&shadow_quality==1&&imposter_quality==1&&!(s2_extender_flags&S2_EXTENDER_OCEAN));
 puts("PASS actual Legacy Extender initialization: exact signed shared doubles, negative zero, independent enable, quality/flags, old INI fallback and whole-mod OFF isolation");return 0;
}
'''
    defines='#define PROFILE '+json.dumps(profile.as_posix())+'\n#define INI '+json.dumps((profile/'TS2Extender.ini').as_posix())+'\n'
    audio_probe.compile_probe('extender-native',prelude+defines+production+harness,{})

if __name__=='__main__':main()
