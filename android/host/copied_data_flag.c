/* Persist the guest-composed shipped-data mask immediately after its property setter. */
#include "host.h"
#include "sims2_edition.h"
#include "settings_xml.h"
#include "readcache.h"
#include <stdio.h>
#include <stdlib.h>

void s2_copied_data_flag_capture(uint32_t value)
{
    const char *data=void_data_dir();
    if(!data||!*data)return;
    const char *publisher,*edition;
#if defined(VOID_PETSTORIES)
    publisher="Electronic Arts";edition="The Sims Pet Stories";
#elif defined(VOID_LIFESTORIES)
    publisher="Electronic Arts";edition="The Sims Life Stories";
#elif defined(VOID_CASTAWAY_ONLY)
    publisher="Electronic Arts";edition="The Sims Castaway Stories";
#else
    publisher=s2_is_stories()?"Electronic Arts":"EA Games";
    edition=s2_profile_game_name();
#endif
    char path[1600];
    int length=snprintf(path,sizeof path,"%s/Documents/%s/%s/Config/userProps.xml",data,publisher,edition);
    if(length<0||(size_t)length>=sizeof path)return;
    void_readcache_flush_all();   /* the copied data reaches its files before the flag that vouches for it */
    if(!s2_xml_update_uint32_or(path,"copiedShippedDataToUserDataFolder","0xeb61e4f7",value))
        void_log("[userdata] copied-data mask XML update failed");
    /* The guest loads a user property file only when its propertyRevision equals the one of
     * TSData/Res/Config/globalProps.xml (property-set loader sub_C57AD0: no revision, or a
     * different one, and the whole file is left out). All four shipped games carry 6. A file
     * written here alone has no revision, so the next start read the mask as 0, re-ran the
     * shipped-data copy (Pet Stories: 13,000 thumbnail writes, ~30 s) and never saw any of
     * the mirrored settings either. A revision the game wrote itself is kept as it is. */
    static const char revision[]="propertyRevision",revision_type[]="0xeb61e4f7";
    size_t bytes=0;
    char *text=s2_xml_read(path,&bytes);
    uint32_t current=0;
    int have=text&&s2_xml_uint32(text,revision,&current);
    free(text);
    if(!have)
    {
        const s2_xml_change add={revision,"AnyUint32",revision_type,"6"};
        if(!s2_xml_update(path,&add,1))
            void_log("[userdata] property revision XML update failed");
    }
}

/* These native wrappers keep the callback-bearing body in the edition DSO,
 * rather than allowing the shared-lifted linker to move it out of that root. */
#if !defined(VOID_CASTAWAY_ONLY) && !defined(VOID_PETSTORIES) && !defined(VOID_LIFESTORIES)
void sub_A0C3FD0A_lifted(void);
void sub_A0C3FD0A(void){sub_A0C3FD0A_lifted();}
#endif
#if defined(VOID_HAS_CASTAWAY) || defined(VOID_CASTAWAY_ONLY)
void sub_00E87FF9_lifted(void);
void sub_00E87FF9(void){sub_00E87FF9_lifted();}
#endif
#ifdef VOID_PETSTORIES
void sub_00E1A042_lifted(void);
void sub_00E1A042(void){sub_00E1A042_lifted();}
#endif
#ifdef VOID_LIFESTORIES
void sub_00DA90E6_lifted(void);
void sub_00DA90E6(void){sub_00DA90E6_lifted();}
#endif
