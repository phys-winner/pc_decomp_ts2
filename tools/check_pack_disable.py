"""Host C regression of production pack switches, registry, paths and ZIP index; no device."""
import json
from pathlib import Path
import re
import struct
import subprocess
import tempfile
import zipfile

from audio_probe import compile_probe
from build_android import ROOT
from check_virtual_query import function


def read(name):
    return (ROOT / name).read_text(encoding="utf-8")


def main():
    host = ROOT / "android/host"
    entry = read("android/host/main.c")
    files = read("android/host/files.c")
    registry = read("android/host/registry.c")
    zip_source = read("android/host/zip_files.c")
    folders = re.findall(r'\{"Sims2(?:EP|SP)\d+\.exe", "(\w+)"\}', entry)
    optional = set(folders) - {"EP9", "Base"}
    options = json.loads(read("android/port.json"))["options"]
    switches = [o for o in options if o["key"].startswith("pack_")]
    # SP8 is a mod-installed IKEA compatibility registry entry (main.c),
    # not a pack shipped by Legacy Collection. Keep testing its runtime
    # always-enabled compatibility behavior below, but require launcher switches for shipped packs.
    catalog = read("android/host/sims2_pack_catalog.c")
    shipped_optional = set(re.findall(r'\{"((?:EP|SP)\d+)", 0x[0-9A-Fa-f]+u\}', catalog))
    assert optional - shipped_optional == {"SP8"}
    assert shipped_optional <= optional
    assert {o["presentFolder"] for o in switches} == shipped_optional
    assert all(o["default"] == "1" and o["type"] == "bool" and o["only"] == ["legacy"] and o["launcherOnly"] for o in switches)
    assert all(o["title"].get("en") and o["title"].get("ru") for o in switches)
    launch = read("android/launcher/android/src/port/launcher/Launch.java")
    assert 'set("PORT_OPTION_" + o.key.toUpperCase(Locale.ROOT), option(o.key))' in launch
    activity = read("android/launcher/android/src/port/launcher/LauncherActivity.java")
    assert "installedFolders.contains(o.presentFolder.toLowerCase" in activity
    assert "StoredArchive.folders(Install.archiveIndex" in activity
    prelude = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <io.h>
#define strcasecmp _stricmp
#define strncasecmp _strnicmp
#define strdup _strdup
static char *strcasestr(const char *s,const char *needle) {
    size_t n=strlen(needle); for(;*s;++s) if(!strncasecmp(s,needle,n)) return (char *)s; return NULL;
}
typedef int pthread_mutex_t;
#define PTHREAD_MUTEX_INITIALIZER 0
static void pthread_mutex_lock(pthread_mutex_t *p){(void)p;}
static void pthread_mutex_unlock(pthread_mutex_t *p){(void)p;}
static void void_blocking_begin(void){}
static void void_blocking_end(void){}
#define DT_UNKNOWN 0
#define DT_DIR 4
#define DT_REG 8
typedef struct fixture_dir DIR;
struct dirent {char d_name[256];};
static DIR *opendir(const char *p){(void)p;return NULL;}
static struct dirent *readdir(DIR *p){(void)p;return NULL;}
static void closedir(DIR *p){(void)p;}
static int fnmatch(const char *p,const char *n,int flags){(void)flags;return strcasecmp(p,n);}
#define FNM_CASEFOLD 0
#define WIN_MAX_PATH 260
#define S_IFREG _S_IFREG
#define S_IFDIR _S_IFDIR
#define S_ISDIR(m) (((m)&_S_IFMT)==_S_IFDIR)
#define ino_t uint64_t
#define strtok_r strtok_s
'''
    includes = '\n#include "' + (host / "sims2_packs.h").as_posix() + '"\n'
    includes += '#include "' + (ROOT / "android/launcher/native/zipmount.c").as_posix() + '"\n'
    platform = r'''
/* Preserve production stat code on a Windows host using a layout-neutral fixture stat. */
struct fixture_stat {
    unsigned st_mode,st_nlink; uint64_t st_ino; long long st_size;
    struct {time_t tv_sec; long tv_nsec;} st_mtim,st_atim,st_ctim;
};
#define stat fixture_stat
static int lstat(const char *path,struct stat *out){
    struct _stat64 st;int r=_stat64(path,&st);if(r)return r;
    memset(out,0,sizeof *out);out->st_mode=st.st_mode;out->st_size=st.st_size;return 0;
}
static char game_root[1024],zip_root[1024],data_root[1024];
static zm_mount *game_zip;
static const char *void_root_dir(void){return game_root;}
static char last_log[512];
static void void_log(const char *fmt,...);
#include <stdarg.h>
static void void_log(const char *fmt,...){
    va_list ap;va_start(ap,fmt);if(!strncmp(fmt,"[packs]",7))vsnprintf(last_log,sizeof last_log,fmt,ap);va_end(ap);
}
static int dircache_stat(const char *path,struct stat *out);
static unsigned s2_extender_flags;
#define S2_EXTENDER_GROUPS 1
static const char s2_extender_downloads_dir[]="";
static const char *s2_extender_download_name(unsigned i){(void)i;return NULL;}
static const char *s2_extender_download_path(const char *p){(void)p;return NULL;}
enum {DC_NOT_LOADED=-2,DC_UNKNOWN=-1,DC_ABSENT=0,DC_FOUND=1};
static int dircache_lookup(const char *d,const char *n,char *a,size_t c,unsigned char *t,int cached){
    (void)d;(void)n;(void)a;(void)c;(void)t;return cached?DC_NOT_LOADED:DC_UNKNOWN;
}
typedef struct {const char *win;char host[1024];} mount_t;
static mount_t mounts[1];static int mount_count=1;
typedef struct {char win[600];char host[1100];} overlay_t;
static overlay_t overlays[1];static int overlay_count;
static char cwd[260]="C:\\Games\\The Sims 2 Legacy\\EP9\\TSBin";
static pthread_mutex_t cwd_lock;
#define REG_SZ_ 1u
#define REG_DWORD_ 4u
static unsigned saves;
static int loading;
static void save_store(void){++saves;}
'''
    # Compile actual ZIP adapter lookup/stat/list bodies plus the actual index reader above.
    zip_code = zip_source[zip_source.index("static const char *relative("):zip_source.index("long long s2_zip_read(")]
    zip_code = function(files, "int s2_gallery_marker_name(") + "\n" + zip_code
    zip_code += '\nstatic int dircache_stat(const char *p,struct stat *st){return !lstat(p,st)?0:s2_zip_stat(p,st);}\n'
    reg_types = registry[registry.index("typedef struct reg_val"):registry.index("static char store_path")]
    reg_code = '\n'.join(function(registry, signature) for signature in (
        "static void normalize_path(", "static reg_key *find_key(", "static reg_key *create_key(",
        "static reg_val *find_value(", "static void set_value(", "void void_reg_seed_string(",
        "void void_reg_seed_dword(", "void void_reg_set_string(", "void void_reg_set_dword(",
        "void void_reg_remove_tree("))
    pack_code = entry[entry.index("#define UC_KEY"):entry.index("void s2r_lib_set_folder(")]
    path_code = '\n'.join(function(files, signature) for signature in (
        "const char *void_overlay_path(", "static int normalize(", "static int resolve_component(",
        "static int walk_components(",
        "static char *to_host_uncounted(const char *windows_path, int *parent_exists, char *normalized_out, int *type)\n{"))
    gather_code = files[files.index("typedef struct {\n    char **names;"):files.index("static void find_destroy(")]
    optional_cases = "\n".join(
        f'_putenv_s("PORT_OPTION_PACK_{folder}","0");assert(!pack_enabled("{folder}"));'
        f'_putenv_s("PORT_OPTION_PACK_{folder}","1");assert(pack_enabled("{folder}"));'
        f'_putenv_s("PORT_OPTION_PACK_{folder}","");'
        for folder in sorted(shipped_optional))
    optional_cases += '\n_putenv_s("PORT_OPTION_PACK_SP8","0");assert(pack_enabled("SP8"));_putenv_s("PORT_OPTION_PACK_SP8","");'
    test = r'''
static void clear_names(find_t *f){for(int i=0;i<f->count;++i)free(f->names[i]);free(f->names);f->names=NULL;f->count=0;}
static void gather_zip(void *arg,const char *name,unsigned char type){find_gather(arg,name,type);}
static void check_visible(int disabled){
    char *p=to_host_uncounted("C:\\Games\\The Sims 2 Legacy\\EP1\\TSData\\file",NULL,NULL,NULL);
    assert(disabled?!p:!!p);free(p);
    p=to_host_uncounted("c:/games/the sims 2 legacy/ep1/TSData/file",NULL,NULL,NULL);
    assert(disabled?!p:!!p);free(p);
    p=to_host_uncounted("C:\\Games\\The Sims 2 Legacy\\EP9\\..\\EP1\\TSData\\file",NULL,NULL,NULL);
    assert(disabled?!p:!!p);free(p);
    p=to_host_uncounted("C:\\Games\\The Sims 2 Legacy\\EP9\\TSData\\file",NULL,NULL,NULL);assert(p);free(p);
    find_t f={0};snprintf(f.dir,sizeof f.dir,"%s",game_root);find_match m={&f,"*",1};
    /* All enumeration paths (cache hits, readdir, ZIP) share find_gather. */
    find_gather(&m,"EP1",DT_DIR);find_gather(&m,"EP9",DT_DIR);find_gather(&m,"Base",DT_DIR);
    assert(f.count==(disabled?2:3));clear_names(&f);
    if(game_zip){
        char path[2048];struct stat st;
        snprintf(path,sizeof path,"%s/EP1/TSData/file",game_root);
        assert(disabled?!s2_zip_find(path):!!s2_zip_find(path));
        assert(disabled?s2_zip_stat(path,&st)!=0:s2_zip_stat(path,&st)==0);
        snprintf(path,sizeof path,"%s/EP1",game_root);
        assert(disabled?s2_zip_stat(path,&st)!=0:s2_zip_stat(path,&st)==0);
        assert(s2_zip_path(path)); /* ZIP still owns hidden paths, preventing fallback. */
        assert(s2_zip_list(game_root,gather_zip,&m));assert(f.count==(disabled?2:3));clear_names(&f);
    }
}
static void check_registry(int disabled){
    seed_registry(1);
    reg_key *k=find_key(UC_KEY "\\Sims2EP1.exe");assert(disabled?!k:!!k);
    if(k){reg_val *installed=find_value(k,"Installed");assert(installed&&installed->type==REG_DWORD_&&*(uint32_t *)installed->data==1);}
    reg_val *v=find_value(find_key(UC_KEY),"EPsInstalled");assert(v);
    assert(disabled?!strstr((char *)v->data,"Sims2EP1.exe"):!!strstr((char *)v->data,"Sims2EP1.exe"));
    assert(find_key(UC_KEY "\\Sims2EP9.exe"));
    assert(strstr(last_log,disabled?"disabled=EP1":"disabled=none"));
}
int main(void){
    snprintf(game_root,sizeof game_root,"%s/game",FIXTURE);
    snprintf(zip_root,sizeof zip_root,"%s",game_root);
    mounts[0].win=s2_game_root();snprintf(mounts[0].host,sizeof mounts[0].host,"%s",game_root);
    snprintf(overlays[0].win,sizeof overlays[0].win,"C:\\Games\\The Sims 2 Legacy\\EP1\\TSData\\file");
    snprintf(overlays[0].host,sizeof overlays[0].host,"%s/overlay-file",FIXTURE);overlay_count=1;
    _putenv_s("PORT_DISTRIBUTION","legacy");
    /* OPTIONAL_CASES */
    const char *values[]={"","1","true","false","garbage","EP1,Base,EP9","00","0 "," 0"};
    for(size_t i=0;i<sizeof values/sizeof values[0];++i){_putenv_s("PORT_OPTION_PACK_EP1",values[i]);assert(pack_enabled("EP1"));}
    _putenv_s("PORT_OPTION_PACK_BASE","0");_putenv_s("PORT_OPTION_PACK_EP9","0");
    assert(pack_enabled("Base")&&pack_enabled("EP9")&&pack_enabled("SP3")&&pack_enabled("EP10"));
    assert(pack_path_enabled("Base/TSData")&&pack_path_enabled("EP9/TSData"));
    _putenv_s("PORT_OPTION_PACK_EP1","");check_registry(0);check_visible(0);
    void_reg_set_dword(UC_KEY "\\Sims2EP1.exe","Installed",0);check_registry(0);
    void_reg_set_string(UC_KEY "\\Sims2EP1.exe\\child","old","stale");
    void_reg_set_string(UC_KEY "\\Sims2EP10.exe","unrelated","keep");
    _putenv_s("PORT_OPTION_PACK_EP1","0");assert(!pack_enabled("ep1"));
    assert(!pack_path_enabled("/ep1/TSData/file")&&!pack_path_enabled("EP1\\TSData"));
    const char bounded[]={'E','P','1'};assert(!pack_path_enabled_n(bounded,sizeof bounded));
    check_registry(1);check_visible(1);
    assert(!find_key(UC_KEY "\\Sims2EP1.exe\\child")&&find_key(UC_KEY "\\Sims2EP10.exe"));
    _putenv_s("PORT_DISTRIBUTION","castaway");assert(pack_enabled("EP1")&&pack_path_enabled("EP1/TSData"));
    unsigned before=saves;seed_registry(16);assert(find_key("HKLM\\Software\\Electronic Arts\\The Sims Castaway Stories"));
    assert(saves>before&&!find_key(UC_KEY "\\Sims2EP1.exe"));
    _putenv_s("PORT_DISTRIBUTION","legacy");_putenv_s("PORT_OPTION_PACK_EP1","1");check_registry(0);check_visible(0);
    /* Stored-only ZIP: no physical TSData directories. Registry uses virtual stat. */
    snprintf(game_root,sizeof game_root,"%s/sidecar",FIXTURE);snprintf(zip_root,sizeof zip_root,"%s",game_root);
    snprintf(mounts[0].host,sizeof mounts[0].host,"%s",game_root);
    char path[2048],index[2048];snprintf(path,sizeof path,"%s/packs.zip",FIXTURE);snprintf(index,sizeof index,"%s/packs.zmi",FIXTURE);
    int fd=_open(path,_O_RDONLY|_O_BINARY);assert(fd>=0);game_zip=zm_open(fd,index,game_root);assert(game_zip);
    check_registry(0);check_visible(0);
    _putenv_s("PORT_OPTION_PACK_EP1","0");check_registry(1);check_visible(1);
    _putenv_s("PORT_OPTION_PACK_EP1","1");check_registry(0);check_visible(0);
    zm_close(game_zip);_close(fd);
    puts("PASS pack parsing, mandatory Base/EP9, CS guard, persisted registry removal/re-enable, folder/overlay visibility, real stored-ZIP index/stat/list");
    return 0;
}
'''
    with tempfile.TemporaryDirectory(prefix="sims2-packs-") as temporary:
        base = Path(temporary)
        for folder in ("Base", "EP1", "EP9"):
            path = base / "game" / folder / "TSData"
            path.mkdir(parents=True)
            (path / "file").write_bytes(b"fixture")
        (base / "sidecar").mkdir()
        archive = base / "packs.zip"
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as z:
            for folder in ("Base", "EP1", "EP9"):
                z.writestr(folder + "/TSData/file", b"fixture")
        entries = []
        with zipfile.ZipFile(archive) as z:
            for info in z.infolist():
                path = info.filename.encode()
                offset = info.header_offset + 30 + len(path)
                entries.append(struct.pack("<QQIIQH", offset, info.file_size, info.CRC, 0, 0, len(path)) + path)
        (base / "packs.zmi").write_bytes(b"ZMI1" + struct.pack("<IQ", len(entries), archive.stat().st_size) + bytes(32) + b"".join(entries))
        definition = '#define FIXTURE ' + json.dumps(base.as_posix()) + '\n'
        code = prelude + includes + platform + zip_code + reg_types + reg_code + pack_code + path_code + gather_code + definition + test.replace("/* OPTIONAL_CASES */", optional_cases)
        compile_probe("pack-disable", code, {"strings.h": "#pragma once\n#define strcasecmp _stricmp\n#define strncasecmp _strnicmp\n"},
                      extra_flags=("/I.", "/wd4996", "/wd4505", "/wd4101"))
        check_java_index(base)


def check_java_index(base):
    """Exercise the exact Java index inventory with a real stored-only index and corrupt inputs."""
    from build_game_apk import JAVA_HOME
    source = read("android/launcher/android/src/port/launcher/StoredArchive.java")
    body = source[source.index("    static java.util.Set<String> folders("):source.index("    private static void u32(")]
    java = '''import java.io.*;import java.nio.charset.StandardCharsets;import java.util.*;
class PackFoldersCheck {
static String key(String p){return p.toLowerCase(Locale.ROOT);}
''' + body + '''
public static void main(String[] args)throws Exception {
Set<String> got=folders(new File(args[0]));
if(!got.equals(new HashSet<>(Arrays.asList("base","ep1","ep9"))))throw new AssertionError(got);
for(int i=1;i<args.length;i++){try{folders(new File(args[i]));throw new AssertionError("accepted corrupt index");}catch(IOException expected){}}
System.out.println("PASS launcher stored-only pack inventory, corrupt/truncated index rejection");
}}
'''
    path = base / "PackFoldersCheck.java"
    path.write_text(java, encoding="utf-8")
    corrupt = base / "bad.zmi"
    corrupt.write_bytes(b"bad")
    truncated = base / "truncated.zmi"
    truncated.write_bytes((base / "packs.zmi").read_bytes()[:-1])
    subprocess.run([str(JAVA_HOME / "bin/javac.exe"), "--release", "8", "-d", str(base), str(path)], check=True)
    subprocess.run([str(JAVA_HOME / "bin/java.exe"), "-ea", "-cp", str(base), "PackFoldersCheck", str(base / "packs.zmi"), str(corrupt), str(truncated)], check=True)


if __name__ == "__main__":
    main()
