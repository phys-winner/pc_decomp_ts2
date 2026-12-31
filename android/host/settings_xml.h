#ifndef S2_SETTINGS_XML_H
#define S2_SETTINGS_XML_H
#include <stddef.h>
#include <stdint.h>
typedef struct {const char *name,*element,*type,*value;} s2_xml_change;
char *s2_xml_read(const char *,size_t *);
/* Preserve every unrelated byte; reject incomplete/ambiguous documents before writing. */
int s2_xml_update(const char *,const s2_xml_change *,size_t);
/* Startup only. Skip conflicting properties on the same validated snapshot. */
int s2_xml_project(const char *,const s2_xml_change *,size_t,uint32_t *skipped);
int s2_xml_valid(const char *,size_t);
int s2_xml_uint(const char *,const char *,int *);
int s2_xml_uint32(const char *,const char *,uint32_t *);
/* Atomically OR a guest-composed AnyUint32 into the document; never clear disk bits. */
int s2_xml_update_uint32_or(const char *,const char *,const char *,uint32_t);
int s2_xml_string(const char *,const char *,char *,size_t);
int s2_xml_bool(const char *,const char *,int *);
#endif
