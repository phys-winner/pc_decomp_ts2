#ifdef VOID_LIFESTORIES
#include "lifestories_bootstrap.h"
#include <stdlib.h>
#include <string.h>
__attribute__((visibility("default"),used)) const char S2_STORIES_BOOTSTRAP_V1[] = "S2_STORIES_BOOTSTRAP_V1:lifestories";
__attribute__((visibility("default"),used)) const char S2_STORIES_ARM32_HOLDS_V1[] = "S2_STORIES_ARM32_HOLDS_V1:lifestories";
int lifestories_bootstrap_paths(struct lifestories_paths *paths)
{
    memset(paths,0,sizeof *paths);
    const char *mode=getenv("PORT_STORIES_BOOTSTRAP");
    if(!mode) return 0;
    if(strcmp(mode,"1")) return -1;
    const char *edition=getenv("PORT_DISTRIBUTION");
    if(!edition || strcmp(edition,"lifestories")) return -1;
    paths->data=getenv("PORT_STORIES_DATA");
    paths->profile=getenv("PORT_STORIES_PROFILE");
    paths->images=getenv("PORT_STORIES_IMAGES");
    paths->log=getenv("PORT_STORIES_LOG");
    paths->runtime=getenv("PORT_STORIES_RUNTIME");
    const char *required[]={paths->data,paths->profile,paths->images,paths->log,paths->runtime};
    for(unsigned i=0;i<sizeof required/sizeof required[0];++i)
        if(!required[i] || required[i][0]!='/' || strlen(required[i])>=1024) return -1;
    if(!strcmp(paths->data,paths->profile) || !strcmp(paths->images,paths->profile)) return -1;
    return 1;
}
#endif
