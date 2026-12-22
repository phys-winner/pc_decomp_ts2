/* LS-only Win32 imports. Contracts and native Windows fixtures: build/gen102/ls5. */
#ifdef VOID_LIFESTORIES
#include "host.h"
#include <time.h>

WINAPI_EXPORT("user32.dll", SetRect, 5)
{
    uint32_t rect=ARG(0);
    if(!rect) return 0;
    for(unsigned i=0;i<4;++i) MEM32(rect+i*4)=ARG(i+1);
    return 1;
}
WINAPI_EXPORT("user32.dll", EqualRect, 2)
{
    if(!ARG(0) || !ARG(1)) return 0;
    for(unsigned i=0;i<4;++i) if(MEM32(ARG(0)+i*4)!=MEM32(ARG(1)+i*4)) return 0;
    return 1; /* Empty RECTs still require identical coordinates. */
}
WINAPI_EXPORT("kernel32.dll", LocalFileTimeToFileTime, 2)
{
    if(!ARG(0) || !ARG(1)) { void_set_last_error(ERROR_INVALID_PARAMETER_); return 0; }
    time_t now=time(NULL); struct tm local;
    if(!localtime_r(&now,&local)) { void_set_last_error(ERROR_INVALID_PARAMETER_); return 0; }
    /* Win32 uses the CURRENT timezone/DST bias, even for historical input.
     * Inverse of the shared FileTimeToLocalFileTime; unsigned wrap is native. */
    uint64_t value=MEM32(ARG(0))|((uint64_t)MEM32(ARG(0)+4)<<32);
    value-=(uint64_t)((int64_t)local.tm_gmtoff*INT64_C(10000000));
    MEM32(ARG(1))=(uint32_t)value; MEM32(ARG(1)+4)=(uint32_t)(value>>32);
    return 1;
}
static int ls_hex(uint16_t c)
{
    if(c>='0' && c<='9') return c-'0';
    if(c>='a' && c<='f') return c-'a'+10;
    if(c>='A' && c<='F') return c-'A'+10;
    return -1;
}
WINAPI_EXPORT("ole32.dll", IIDFromString, 2)
{
    uint32_t text=ARG(0),out=ARG(1);
    if(!out) return 0x80070057u; /* E_INVALIDARG */
    if(!text) { for(unsigned i=0;i<16;++i) MEM8(out+i)=0; return 0; }
    unsigned length=0;
    while(length<=38 && MEM16(text+2*length)) ++length;
    if(length!=38) return 0x80070057u;
    const uint32_t bad=0x800401F4u; /* CO_E_IIDSTRING */
    if(MEM16(text)!='{') return bad;
    unsigned at=1; uint32_t value=0;
    for(unsigned i=0;i<8;++i) {
        int digit=ls_hex(MEM16(text+2*at++));
        if(digit<0) { MEM32(out)=value; return bad; }
        value=(value<<4)|(unsigned)digit;
    }
    MEM32(out)=value;
    if(MEM16(text+2*at++)!='-') return bad;
    for(unsigned field=0;field<2;++field) {
        value=0;
        for(unsigned i=0;i<4;++i) {
            int digit=ls_hex(MEM16(text+2*at++)); if(digit<0) return bad;
            value=(value<<4)|(unsigned)digit;
        }
        if(MEM16(text+2*at++)!='-') return bad;
        MEM16(out+4+field*2)=(uint16_t)value;
    }
    for(unsigned i=0;i<8;++i) {
        int high=ls_hex(MEM16(text+2*at++)),low=ls_hex(MEM16(text+2*at++));
        if(high<0 || low<0) return bad;
        if(i==1 && MEM16(text+2*at++)!='-') return bad;
        MEM8(out+8+i)=(uint8_t)((high<<4)|low);
    }
    return MEM16(text+2*at)=='}'?0:bad;
}
/* No host adapter enumeration is exposed to LS: documented ERROR_NO_DATA. */
WINAPI_EXPORT("iphlpapi.dll", GetAdaptersInfo, 2)
{
    if(!ARG(1)) return ERROR_INVALID_PARAMETER_;
    MEM32(ARG(1))=0; return 232u;
}
/* LS has no console; mirror the existing ReadConsoleInputW failure contract. */
WINAPI_EXPORT("kernel32.dll", ReadConsoleInputA, 4)
{
    if(ARG(3)) MEM32(ARG(3))=0;
    void_set_last_error(ERROR_INVALID_HANDLE_); return 0;
}
/* Device controls and GDI raster transfers are unsupported, never fake success. */
WINAPI_EXPORT("kernel32.dll", DeviceIoControl, 8)
{
    if(ARG(6)) MEM32(ARG(6))=0;
    void_set_last_error(ERROR_NOT_SUPPORTED_); return 0;
}
WINAPI_EXPORT("gdi32.dll", StretchBlt, 11)
{
    void_set_last_error(120u); return 0; /* ERROR_CALL_NOT_IMPLEMENTED */
}
#endif
