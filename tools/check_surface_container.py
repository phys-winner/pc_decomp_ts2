"""Execute production GetContainer/texture QI with the real guest COM stack wrapper."""
import argparse
import ctypes as C
from pathlib import Path
import re
import subprocess
import tempfile

from build_android import CLANG, ROOT
from check_virtual_query import function

PRELUDE = r'''
typedef unsigned char uint8_t;
typedef unsigned int uint32_t;
#define NULL ((void*)0)
#define D3D_OK 0u
#define E_NOINTERFACE_ 0x80004002u
#define D3DERR_INVALIDCALL 0x8876086Cu
#define D3DRTYPE_TEXTURE 3u
#define D3DRTYPE_VOLUMETEXTURE 4u
#define D3DRTYPE_CUBETEXTURE 5u
typedef struct { uint32_t guest;int refs; } void_com_object;
typedef struct { void_com_object com; } d3d_device;
typedef struct { void_com_object com;uint32_t rtype; } d3d_texture;
typedef struct { void_com_object com;d3d_device *dev;d3d_texture *container; } d3d_surface;
static uint8_t guest[16384];
static uint32_t g_esp,g_eax,result[6];
static d3d_device device;
static d3d_texture texture;
static d3d_surface surface;
#define MEM32(a) (*(uint32_t*)(guest+(uint32_t)(a)))
#define ARG(n) MEM32(g_esp+4u+4u*(n))
#define THIS_ ARG(0)
#define TEX ((d3d_texture*)void_com_host(THIS_))
static void *void_com_host(uint32_t p) {
 if(p==surface.com.guest)return &surface;
 if(p==texture.com.guest)return &texture;
 if(p==device.com.guest)return &device;
 __builtin_trap();
}
static uint32_t void_com_addref(void_com_object *o){return ++o->refs;}
static int void_guid_equal(uint32_t p,const uint8_t *iid){
 if(!p)return 0;
 for(int n=0;n<16;++n)if(guest[p+n]!=iid[n])return 0;
 return 1;
}
'''
WRAPPER = r'''
__declspec(dllexport) uint32_t *run_case(uint32_t kind,uint32_t iid,uint32_t query) {
 const uint8_t *ids[]={IID_IUnknown,IID_IDirect3DDevice9,IID_IDirect3DResource9,
  IID_IDirect3DBaseTexture9,IID_IDirect3DTexture9,IID_IDirect3DCubeTexture9,
  IID_IDirect3DVolumeTexture9,IID_IDirect3DSurface9};
 for(unsigned n=0;n<sizeof guest;++n)guest[n]=0;
 device.com.guest=0x1000;device.com.refs=19;
 texture.com.guest=0x2000;texture.com.refs=17;texture.rtype=kind;
 surface.com.guest=0x3000;surface.com.refs=13;surface.dev=&device;
 surface.container=kind?&texture:NULL;
 for(int n=0;n<16;++n)guest[0x100+n]=ids[iid][n];
 g_esp=0x800;MEM32(g_esp)=0xDEAD0000;
 ARG(0)=(query&1)?texture.com.guest:surface.com.guest;ARG(1)=0x100;ARG(2)=(query&2)?0:0x400;
 MEM32(0x400)=0xBADF00D;MEM32(0x810)=0xAABBCCDD;
 if(query&1)tex_QueryInterface();else surf_GetContainer();
 result[0]=g_eax;result[1]=g_esp;result[2]=MEM32(0x400);
 result[3]=texture.com.refs;result[4]=device.com.refs;result[5]=MEM32(0x810);
 return result;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source', type=Path, default=ROOT/'android/host/d3d9_resource.c')
    args = p.parse_args()
    source = args.source.read_text(encoding='utf-8')
    com = (ROOT/'android/host/com.h').read_text(encoding='utf-8')
    macro = com[com.index('#define COM_METHOD('):com.index('/* An unimplemented slot:')]
    ids = '\n'.join(re.findall(r'^static const uint8_t IID_.*$',
                               (ROOT/'android/host/d3d9_internal.h').read_text(), re.M))
    helper = function(source, 'static int texture_interface(') if 'static int texture_interface(' in source else ''
    body = '\n'.join((PRELUDE, ids, macro, helper,
        function(source, 'COM_METHOD(surf, GetContainer,'),
        function(source, 'COM_METHOD(tex, QueryInterface,'), WRAPPER))
    with tempfile.TemporaryDirectory(prefix='sims2-container-') as folder:
        folder = Path(folder); c, obj, dllpath = (folder/name for name in ('check.c','check.obj','check.dll'))
        c.write_text(body,encoding='utf-8')
        subprocess.run([str(CLANG),'--target=x86_64-pc-windows-msvc','-O2','-fno-builtin',
                        '-c',str(c),'-o',str(obj)],check=True)
        subprocess.run([str(CLANG.with_name('ld.lld.exe')),'-flavor','link','/dll','/noentry',
                        '/out:'+str(dllpath),str(obj)],check=True)
        dll = C.CDLL(str(dllpath));dll.run_case.argtypes=[C.c_uint32]*3
        dll.run_case.restype=C.POINTER(C.c_uint32)
        count = 0
        try:
            for query in (0,1):
                for kind in ((0,3,4,5) if not query else (3,4,5)):
                    allowed={0,1} if not kind else {0,2,3,{3:4,4:6,5:5}[kind]}
                    for iid in range(8):
                        actual=list(dll.run_case(kind,iid,query)[:6]);success=iid in allowed
                        expected=[0 if success else 0x80004002,0x810,
                                  (0x2000 if kind else 0x1000) if success else 0,
                                  17+int(success and bool(kind)),19+int(success and not kind),0xAABBCCDD]
                        assert actual==expected,(query,kind,iid,actual,expected)
                        count += 1
            actual=list(dll.run_case(0,0,2)[:6])
            assert actual==[0x8876086C,0x810,0xBADF00D,17,19,0xAABBCCDD],actual
            count += 1
        finally:
            C.windll.kernel32.FreeLibrary.argtypes=[C.c_void_p]
            C.windll.kernel32.FreeLibrary(dll._handle)
    print(f'PASS {count} actual COM calls: parent IID, null failure, reference counts, exact stdcall stack')


if __name__=='__main__':
    main()
