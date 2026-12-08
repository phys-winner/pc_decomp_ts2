#pragma once

/* Report first native admission, including on concurrent guest threads.
 * Later calls only load the flag. The log needs no ordering with guest data. */
static inline void cs_native_active(unsigned *reported, const char *name)
{
    if (!__atomic_load_n(reported, __ATOMIC_RELAXED) &&
        !__atomic_exchange_n(reported, 1u, __ATOMIC_RELAXED))
        void_log("[native] cs %s active", name);
}
