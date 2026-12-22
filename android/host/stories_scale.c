/* One live logical-canvas scale policy. The renderer retains physical storage. */
#include "host.h"
#include "sims2_settings.h"
#include "stories_scale.h"
#include "settings_policy.h"
#include "edition_binding.h"
#include <stdatomic.h>
#include <math.h>
static _Atomic int stories_scale=300;
void s2_stories_scale_start(int requested)
{stories_scale=requested<100?100:requested>300?300:requested;}
int s2_stories_scale_value(void)
{
    int scale=stories_scale;const char *qa=getenv("S2_UI_SCALE");
    if(qa&&*qa){char *end;long value=strtol(qa,&end,10);if(!*end)scale=value<100?100:value>300?300:(int)value;}
    return scale;
}
void s2_stories_scale_resolution(int *w,int *h)
{
    int pw,ph;s2_physical_size(&pw,&ph);if(pw<=0||ph<=0){pw=1280;ph=720;}
    double factor=s2_stories_scale_value()/100.0;
    if(factor*1024>pw)factor=(double)pw/1024;
    if(factor*600>ph)factor=(double)ph/600;
    if(factor<1)factor=1;
    *h=((int)ceil(ph/factor)+1)&~1;*w=((int)lround((double)pw * *h/ph)+1)&~1;
    if(*h<600){*h=600;*w=((int)lround((double)pw*600/ph)+1)&~1;}
    if(*w<1024){*w=1024;*h=((int)lround((double)ph*1024/pw)+1)&~1;}
}
int s2_ui_scale_resize(int);
int s2_stories_scale_apply(int requested)
{
    unsigned ed=s2_edition()->id;const char *qa=getenv("S2_UI_SCALE");
    if(ed<S2_EDITION_PS||ed>S2_EDITION_LS||requested<100||requested>300||(qa&&*qa))return 0;
    int previous=stories_scale;stories_scale=requested;
    if(!s2_ui_scale_resize(requested)){stories_scale=previous;return 0;}
    s2_policy_committed("s2UIScale",requested);return 1;
}
