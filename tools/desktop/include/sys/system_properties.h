/* Android debug properties do not exist in the isolated Linux test host. */
#ifndef S2_DESKTOP_SYSTEM_PROPERTIES_H
#define S2_DESKTOP_SYSTEM_PROPERTIES_H
#define PROP_VALUE_MAX 92
static inline int __system_property_get(const char *name, char *value)
{
    (void)name;
    value[0] = 0;
    return 0;
}
#endif
