"""Offline damaged Downloads report contract and Java notice/acknowledgement checks."""
import ctypes
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from check_gallery_hygiene import c_function

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "android/app/src/org/sims2/port"

FIXTURE = r'''package org.sims2.port;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.lang.reflect.*;
import java.util.*;
public class DamagedPackageNoticeCheck {
 static String template;
 static class R {static class string {static int damaged_packages_text;}}
 static String text(int id,Object...args){return String.format(Locale.ROOT,template,args);}
 static void require(boolean value,String what){if(!value)throw new AssertionError(what);}
 static void write(File file,String value)throws Exception{Files.write(file.toPath(),value.getBytes(StandardCharsets.UTF_8));}
 static void scheduling(File profile)throws Exception{
  profile.mkdirs();java.util.concurrent.atomic.AtomicLong clock=new java.util.concurrent.atomic.AtomicLong();
  DamagedPackageNotice helper=new DamagedPackageNotice(profile,clock::get);
  Field workerField=DamagedPackageNotice.class.getDeclaredField("worker");workerField.setAccessible(true);
  java.util.concurrent.ExecutorService worker=(java.util.concurrent.ExecutorService)workerField.get(helper);
  Field next=DamagedPackageNotice.class.getDeclaredField("nextPoll");next.setAccessible(true);
  Field pending=DamagedPackageNotice.class.getDeclaredField("pending");pending.setAccessible(true);
  try{
   helper.poll();worker.submit(()->{}).get();require(next.getLong(helper)==5000,"initial missing report polls in five seconds");
   clock.set(5000);helper.poll();worker.submit(()->{}).get();require(next.getLong(helper)==10000,"missing report keeps early cadence");
   File report=new File(profile,"damaged-packages.txt");clock.set(6000);
   write(report,"late.package\t4096\n");report.setLastModified(System.currentTimeMillis()+1000);
   clock.set(10000);helper.poll();worker.submit(()->{}).get();
   require(pending.get(helper)==null&&next.getLong(helper)==15000,"new report gets a five-second confirmation");
   clock.set(15000);helper.poll();worker.submit(()->{}).get();
   DamagedPackageNotice.Notice notice=helper.poll();require(notice!=null,"report at six seconds is shown at fifteen");
   helper.markShown(notice);worker.submit(()->{}).get();
   clock.set(20000);helper.poll();worker.submit(()->{}).get();require(next.getLong(helper)==25000,"acknowledged early set still polls cheaply every five seconds");
   clock.set(180001);helper.poll();worker.submit(()->{}).get();require(next.getLong(helper)==240001,"three-minute window backs off to sixty seconds");
   write(report,"changed.package\t8192\n");report.setLastModified(System.currentTimeMillis()+2000);
   clock.set(240001);helper.poll();worker.submit(()->{}).get();
   require(next.getLong(helper)==245001,"deadline uses refresh result rather than preceding sixty-second delay");
   clock.set(245001);helper.poll();worker.submit(()->{}).get();require(helper.poll()!=null,"late new set confirms promptly");
  }finally{helper.close();}
 }
 public static void main(String[] args)throws Exception{
  File profile=new File(args[0]);profile.mkdirs();File report=new File(profile,"damaged-packages.txt");
  StringBuilder rows=new StringBuilder();
  for(int i=0;i<200;i++)rows.append(String.format(Locale.ROOT,"folder/mod%03d.package\t%d\n",i,i));
  write(report,rows.toString());
  DamagedPackageNotice.Notice n=DamagedPackageNotice.read(report);
  require(n!=null&&n.count==200,"bounded count");
  require(n.names.split("\n").length==5&&!n.names.contains("mod005"),"first five names only");
  File galleryProfile=new File("castaway-userdata");
  DamagedPackageNotice.Notice notice=n;
  for(int i=1;i<args.length;i++){
   template=args[i];
   String message=__DIALOG__;
   String path="Sims2/castaway-userdata/damaged-packages.txt";
   require(message.contains("200")&&message.endsWith(n.names),"localized count and file list");
   require(message.contains(path)&&message.indexOf("Sims2/")==message.lastIndexOf("Sims2/")
       &&message.indexOf("damaged-packages.txt")==message.lastIndexOf("damaged-packages.txt"),"exact edition path");
  }
  require(args.length>=22,"all locales");
  List<String> reversed=Arrays.asList(rows.toString().trim().split("\n"));Collections.reverse(reversed);
  write(report,String.join("\n",reversed)+"\n");
  require(n.hash.equals(DamagedPackageNotice.read(report).hash),"set hash ignores enumeration order");
  write(report,rows.toString()+"extra.package\t1\n");require(DamagedPackageNotice.read(report)==null,"201 rows rejected");
  write(report,"bad.package\t-1\n");require(DamagedPackageNotice.read(report)==null,"negative size rejected");
  write(report,"missing size\n");require(DamagedPackageNotice.read(report)==null,"malformed report rejected");
  DamagedPackageNotice helper=new DamagedPackageNotice(profile);
  try{
   Method refresh=DamagedPackageNotice.class.getDeclaredMethod("refresh");refresh.setAccessible(true);
   Field pending=DamagedPackageNotice.class.getDeclaredField("pending");pending.setAccessible(true);
   write(report,"zero.package\t4096\n");report.setLastModified(1);refresh.invoke(helper);
   require(pending.get(helper)==null,"stale report suppressed");
   report.setLastModified(System.currentTimeMillis()+1000);
   refresh.invoke(helper);require(pending.get(helper)==null,"settling observation");refresh.invoke(helper);
   DamagedPackageNotice.Notice first=(DamagedPackageNotice.Notice)pending.get(helper);
   require(first!=null&&first.count==1,"fresh stable report shown");helper.markShown(first);
   File marker=new File(profile,"damaged-packages.shown");
   long until=System.currentTimeMillis()+5000;
   while(!marker.isFile()&&System.currentTimeMillis()<until)Thread.sleep(10);
   require(marker.isFile(),"once-per-set marker persisted");
   refresh.invoke(helper);require(pending.get(helper)==null,"same set not shown twice");
   write(report,"zero.package\t8192\n");report.setLastModified(System.currentTimeMillis()+1000);
   refresh.invoke(helper);refresh.invoke(helper);
   require(pending.get(helper)!=null,"new set after size change");
   Field cached=DamagedPackageNotice.class.getDeclaredField("cached");cached.setAccessible(true);
   Object cachedNotice=cached.get(helper);refresh.invoke(helper);
   require(cached.get(helper)==cachedNotice,"unchanged report must not be reread/hashed");
   Field delay=DamagedPackageNotice.class.getDeclaredField("pollDelay");delay.setAccessible(true);
   helper.markShown((DamagedPackageNotice.Notice)pending.get(helper));
   require(delay.getLong(helper)==5000,"shown set keeps the five-second early cadence");
   // Wait for acknowledgement I/O before deliberately removing the fixture report.
   Field workerField=DamagedPackageNotice.class.getDeclaredField("worker");workerField.setAccessible(true);
   ((java.util.concurrent.ExecutorService)workerField.get(helper)).submit(()->{}).get();
   require(report.delete(),"delete fixture report");refresh.invoke(helper);
   require(pending.get(helper)==null&&cached.get(helper)==null,"retracted report clears queued notice");
   require(delay.getLong(helper)==5000,"missing report keeps the five-second early cadence");
   // Restore the original set marker so the unchanged restart test still checks its original case.
   helper.markShown(first);
   ((java.util.concurrent.ExecutorService)workerField.get(helper)).submit(()->{}).get();
  }finally{helper.close();}
  DamagedPackageNotice restarted=new DamagedPackageNotice(profile);
  try{
   write(report,"zero.package\t4096\n");report.setLastModified(System.currentTimeMillis()+1000);
   Method refresh=DamagedPackageNotice.class.getDeclaredMethod("refresh");refresh.setAccessible(true);
   refresh.invoke(restarted);refresh.invoke(restarted);
   Field pending=DamagedPackageNotice.class.getDeclaredField("pending");pending.setAccessible(true);
   require(pending.get(restarted)==null,"persisted acknowledgement survives restart");
  }finally{restarted.close();}
  scheduling(new File(args[0],"schedule"));
  System.out.println("PASS notice counts, names, RU/EN, cached hashes, acknowledgements and actual five-second scheduling");
 }
}
'''



NATIVE_FIXTURE = r"""
typedef long long off_t;
typedef long long ssize_t;
typedef unsigned long long size_t;
struct timespec { long long tv_sec, tv_nsec; };
struct stat { long long st_dev, st_ino; off_t st_size; struct timespec st_mtim; int st_mode; };
static struct timespec fixture_now;
#define CLOCK_REALTIME 0
static int clock_gettime(int clock, struct timespec *out) { *out=fixture_now; return 0; }
static int memcmp(const void *a,const void *b,size_t n) {
 const unsigned char *x=a,*y=b; for(size_t i=0;i<n;i++)if(x[i]!=y[i])return x[i]-y[i]; return 0;
}
void *memcpy(void *dst,const void *src,size_t n){unsigned char*d=dst;const unsigned char*s=src;for(size_t i=0;i<n;i++)d[i]=s[i];return dst;}
void *memset(void *dst,int value,size_t n){unsigned char*d=dst;for(size_t i=0;i<n;i++)d[i]=value;return dst;}
static int strcmp(const char*a,const char*b){while(*a&&*a==*b){a++;b++;}return (unsigned char)*a-(unsigned char)*b;}
static int strncasecmp(const char*a,const char*b,size_t n){
 for(size_t i=0;i<n;i++){int x=a[i],y=b[i];if(x>='A'&&x<='Z')x+=32;if(y>='A'&&y<='Z')y+=32;if(x!=y||!x)return x-y;}return 0;
}
typedef struct { char *relative, *path; off_t size; struct stat identity; } damaged_package;
static damaged_package damaged_packages[200];
static unsigned damaged_count;
static int damaged_dirty, damaged_lock, damaged_changed, signals, freed;
static void pthread_mutex_lock(int *p){}
static void pthread_mutex_unlock(int *p){}
static void pthread_cond_signal(int *p){++signals;}
static const char *profile_package(const char *p){return p;}
static void free(void *p){if(p)++freed;}
enum { DAMAGED_INCONCLUSIVE = -1, DAMAGED_REPAIRED = 0, DAMAGED_CONFIRMED = 1 };
#define ENOENT 2
#define EINTR 4
#define EIO 5
static int errno, fixture_errno=EIO;
#define O_RDONLY 0
#define O_CLOEXEC 1
#define O_NONBLOCK 2
#define S_ISREG(mode) ((mode)==1)
static struct stat fixture_stat;
static unsigned char fixture_magic[4];
static int fixture_open=9, fixture_read=4, fixture_stat_error, fixture_fstat_error, fixture_mutate;
static int fixture_fstats, fixture_stats;
static int open(const char *path,int flags){if(fixture_open<0)errno=fixture_errno;return fixture_open;}
static int close(int fd){return 0;}
static int fstat(int fd,struct stat *out){
 ++fixture_fstats;*out=fixture_stat;if(fixture_mutate&&fixture_fstats==2)out->st_size++;
 if(fixture_fstat_error)errno=fixture_errno;return fixture_fstat_error;
}
static int stat(const char *path,struct stat *out){++fixture_stats;*out=fixture_stat;if(fixture_stat_error)errno=fixture_errno;return fixture_stat_error;}
static ssize_t pread(int fd,void *out,size_t size,off_t offset){
 for(int i=0;i<fixture_read&&i<4;i++)((unsigned char*)out)[i]=fixture_magic[i];
 if(fixture_read<0)errno=fixture_errno;return fixture_read;
}
__FUNCTIONS__
#ifdef _WIN32
#define EXPORT __declspec(dllexport)
int notice_entry(void*a,unsigned b,void*c){return 1;}
#else
#define EXPORT __attribute__((visibility("default")))
#endif
EXPORT int notice_fixture(void) {
 struct stat before={1,2,4096,{90,100}}, after=before, current=before;
 unsigned char header[4]={0};
 for(int got=-1;got<4;got++)if(damaged_probe_candidate(&before,&after,&current,header,got,4096))return 1;
 if(damaged_probe_candidate(&before,&after,&current,header,4095,4096))return 2;
 if(!damaged_probe_candidate(&before,&after,&current,header,4096,4096))return 3;
 header[0]='D';header[1]='B';header[2]='P';header[3]='F';
 if(damaged_probe_candidate(&before,&after,&current,header,4096,4096))return 4;
 if(damaged_probe_candidate(&before,&after,&current,header,4,4096))return 5;
 header[0]=0;header[1]=0;header[2]=0;header[3]=0;
 after.st_size++;if(damaged_probe_candidate(&before,&after,&current,header,4096,4096))return 6;after=before;
 after.st_mtim.tv_nsec++;if(damaged_probe_candidate(&before,&after,&current,header,4096,4096))return 7;after=before;
 current.st_mtim.tv_sec++;if(damaged_probe_candidate(&before,&after,&current,header,4096,4096))return 8;current=before;
 current.st_ino++;if(damaged_probe_candidate(&before,&after,&current,header,4096,4096))return 9;current=before;
 fixture_now.tv_sec=100;fixture_now.tv_nsec=99;if(damaged_metadata_old(&before))return 10;
 fixture_now.tv_nsec=100;if(!damaged_metadata_old(&before))return 11;
 before.st_mtim.tv_sec=91;if(damaged_metadata_old(&before))return 12;
 before.st_mtim.tv_sec=89;if(!damaged_metadata_old(&before))return 13;
 unsigned expected[]={2,4,8,16,32,64,128,256,300,300};unsigned delay=1;
 for(unsigned i=0;i<10;i++){delay=damaged_retry_delay(delay,0);if(delay!=expected[i])return 14;}
 if(damaged_retry_delay(delay,1)!=1)return 15;
 damaged_packages[0].relative="a.package";damaged_packages[1].relative="b.package";damaged_count=2;
 damaged_package_remove("Downloads/a.package");
 if(damaged_count!=1||strcmp(damaged_packages[0].relative,"b.package")||!damaged_dirty||freed!=1||signals!=1)return 16;
 damaged_dirty=0;damaged_package_remove("Downloads/missing.package");if(damaged_count!=1||damaged_dirty)return 17;
 damaged_package_remove("Downloads/b.package");if(damaged_count||!damaged_dirty||freed!=2||signals!=2)return 18;
 damaged_package entry={"x.package","Downloads/x.package",4096,before};entry.identity.st_mode=1;
 fixture_stat=entry.identity;fixture_fstats=0;
 if(damaged_entry_current(&entry)!=DAMAGED_CONFIRMED)return 19;
 fixture_magic[0]='D';fixture_magic[1]='B';fixture_magic[2]='P';fixture_magic[3]='F';
 if(damaged_entry_current(&entry)!=DAMAGED_REPAIRED)return 20;memset(fixture_magic,0,4);
 fixture_stat.st_mtim.tv_nsec++;if(damaged_entry_current(&entry)!=DAMAGED_REPAIRED)return 21;fixture_stat=entry.identity;
 fixture_stat.st_ino++;if(damaged_entry_current(&entry)!=DAMAGED_REPAIRED)return 22;fixture_stat=entry.identity;
 fixture_read=3;if(damaged_entry_current(&entry)!=DAMAGED_INCONCLUSIVE)return 23;
 fixture_read=-1;if(damaged_entry_current(&entry)!=DAMAGED_INCONCLUSIVE)return 24;fixture_read=4;
 fixture_open=-1;if(damaged_entry_current(&entry)!=DAMAGED_INCONCLUSIVE)return 25;fixture_open=9;
 fixture_stat_error=1;if(damaged_entry_current(&entry)!=DAMAGED_INCONCLUSIVE)return 26;fixture_stat_error=0;
 fixture_fstat_error=1;if(damaged_entry_current(&entry)!=DAMAGED_INCONCLUSIVE)return 27;fixture_fstat_error=0;
 fixture_fstats=0;fixture_mutate=1;if(damaged_entry_current(&entry)!=DAMAGED_REPAIRED)return 28;fixture_mutate=0;
 fixture_errno=ENOENT;fixture_open=-1;if(damaged_entry_current(&entry)!=DAMAGED_REPAIRED)return 33;fixture_open=9;
 fixture_stat_error=1;if(damaged_entry_current(&entry)!=DAMAGED_REPAIRED)return 34;fixture_stat_error=0;
 fixture_errno=EINTR;fixture_read=-1;if(damaged_entry_current(&entry)!=DAMAGED_INCONCLUSIVE)return 35;
 fixture_read=4;fixture_fstats=0;if(damaged_entry_current(&entry)!=DAMAGED_CONFIRMED)return 36;
 fixture_errno=EIO;
 fixture_fstats=0;fixture_stats=0;
 if(!package_cached_metadata("Downloads/valid.package",9,0,&after,&current)||fixture_fstats!=1||fixture_stats)return 29;
 fixture_fstats=0;fixture_stats=0;
 if(!package_cached_metadata("Downloads/valid.package",-1,&fixture_stat,&after,&current)||fixture_fstats||fixture_stats!=1)return 30;
 damaged_packages[0]=entry;damaged_count=1;damaged_packages[0].identity.st_mtim.tv_nsec++;
 damaged_discard_snapshot(&entry);if(damaged_count!=1)return 31;
 damaged_packages[0].identity=entry.identity;int freed_before=freed;
 damaged_discard_snapshot(&entry);if(damaged_count||freed!=freed_before+2)return 32;
 return 0;
}
"""


def native_fixture(native):
    functions = []
    for name in ("package_metadata_equal", "damaged_probe_candidate", "damaged_metadata_old",
                 "damaged_retry_delay", "damaged_package_remove", "damaged_entry_current",
                 "damaged_discard_snapshot", "package_cached_metadata"):
        signature = r"static [^;{}]*?\b" + name + r"\([^)]*\)"
        match = re.search(signature, native)
        assert match, name
        functions.append(match[0] + c_function(native, signature))
    with tempfile.TemporaryDirectory(prefix="sims2-damaged-native-") as temporary:
        out = Path(temporary)
        source = out / "notice.c"
        source.write_text(NATIVE_FIXTURE.replace("__FUNCTIONS__", "\n".join(functions)), encoding="utf-8")
        if os.name == "nt":
            from build_android import CLANG
            obj, library = out / "notice.o", out / "notice.dll"
            subprocess.run([str(CLANG), "--target=x86_64-w64-windows-gnu", "-ffreestanding", "-fno-builtin",
                            "-fno-stack-protector", "-c", str(source), "-o", str(obj)], check=True)
            subprocess.run([str(CLANG.with_name("ld.lld.exe")), "-m", "i386pep", "--shared", "--entry=notice_entry",
                            str(obj), "-o", str(library)], check=True)
        else:
            compiler = shutil.which("clang") or shutil.which("cc")
            assert compiler, "a host C compiler is required"
            library = out / "notice.so"
            subprocess.run([compiler, "-shared", "-fPIC", "-ffreestanding", "-fno-builtin", str(source),
                            "-o", str(library)], check=True)
        loaded = ctypes.CDLL(str(library))
        try:
            code = loaded.notice_fixture()
            assert code == 0, "native metadata/header/retraction/backoff fixture failed: " + str(code)
        finally:
            if os.name == "nt":
                release = ctypes.windll.kernel32.FreeLibrary
                release.argtypes = [ctypes.c_void_p]
                release(loaded._handle)
    print("PASS actual C guards: partial/error/DBPF reads, growing metadata, ten-second age, retraction and exponential backoff")


def main():
    native = (ROOT / "android/host/files.c").read_text(encoding="utf-8")
    java = (APP / "DamagedPackageNotice.java").read_text(encoding="utf-8")
    activity = (APP / "GameActivity.java").read_text(encoding="utf-8")
    probe = c_function(native, r"static int package_prepare\([^)]*\)")
    record = c_function(native, r"static void damaged_package_record\([^)]*\)")
    writer = c_function(native, r"static void \*damaged_report_worker\([^)]*\)")
    assert "[downloads] damaged package skipped:" in record
    assert re.search(r"#define DAMAGED_PACKAGE_LIMIT\s+200\b", native)
    assert "damaged_count == DAMAGED_PACKAGE_LIMIT" in record
    assert "strcmp(damaged_packages[i].relative, relative)" in record
    assert '"Downloads/", 10' in record and "relative += 10" in record
    candidate = c_function(native, r"static int damaged_probe_candidate\([^)]*\)")
    metadata = c_function(native, r"static int package_metadata_equal\([^)]*\)")
    old = c_function(native, r"static int damaged_metadata_old\([^)]*\)")
    remove = c_function(native, r"static void damaged_package_remove\([^)]*\)")
    retry = c_function(native, r"static unsigned damaged_retry_delay\([^)]*\)")
    enumeration = c_function(native, r"static int fill_find_data\([^)]*\)")
    assert 'got >= 4 && got >= expected && memcmp(header, "DBPF", 4)' in candidate
    assert 'got < 4 || !memcmp(header, "DBPF", 4)' in record
    assert "package_metadata_equal(before, after)" in candidate and "package_metadata_equal(after, current)" in candidate
    for field in ("st_dev", "st_ino", "st_size", "st_mtim.tv_sec", "st_mtim.tv_nsec"):
        assert field in metadata
    assert "st_mtim.tv_sec + 10" in old and "now.tv_nsec >= st->st_mtim.tv_nsec" in old
    assert "package_metadata_equal(&identity, &p->checked_stat)" in probe
    assert "package_metadata_equal(&current, &p->checked_stat)" in probe
    assert "p->checked_stat = identity" in probe and "before = st" in probe
    retained = c_function(native, r"static int package_take_probe\([^)]*\)")
    assert "!p->checked" in retained and "package_forget(path)" in retained
    assert "package_metadata_equal(&identity, &p->checked_stat)" in retained
    assert not re.search(r"\bstat\s*\(", retained), "retained opens must not stat paths"
    assert len(re.findall(r"\bfstat\s*\(", retained)) == 1
    cache_metadata = c_function(native, r"static int package_cached_metadata\([^)]*\)")
    descriptor = c_function(cache_metadata, r"if \(fd >= 0\)")
    assert "fstat(fd, identity)" in descriptor and not re.search(r"\bstat\s*\(", descriptor)
    assert "package_cached_metadata(path, fd, result, &identity, &current)" in probe
    assert "!own_fd && !refresh ? (current = identity, 1) : !stat(path, &current)" in probe
    assert probe.index("int cacheable =") < probe.index("void_blocking_end();")
    blocked = probe.split("void_blocking_begin();", 1)[1].split("void_blocking_end();", 1)[0]
    assert not re.search(r"(?:\*direct_result|\*result|\bp->\w+|\bf->\w+)\s*=(?!=)", blocked), "probe writes guest-visible state while released"
    assert "requested.st_dev" in blocked and "result->" not in blocked
    acquired = probe.split("void_blocking_end();", 1)[1]
    assert acquired.index("p->mutation != mutation") < acquired.index("*direct_result = measured")
    assert "uint64_t mutation = p ? p->mutation : 0" in probe
    forget = c_function(native, r"static void package_forget\([^)]*\)")
    assert "++p->mutation" in forget
    lazy = c_function(native, r"static int file_open_now\([^)]*\)")
    assert lazy.index("package_prepare(path, fd, NULL, &direct_size)") < lazy.index("int same_path =")
    assert lazy.index("if (!f->lazy || !same_path") < lazy.index("f->direct_size = direct_size")
    create = c_function(native, r"static uint32_t create_file_uncounted\([^)]*\)")
    assert "package_prepare(probe_path, fd, NULL, &direct_size)" in create
    assert "&f->direct_size" not in create
    assert "void_handle_get(h, VOID_OBJ_FILE) == held" in create and "f->fd == fd" in create
    assert "f->direct_size == previous_size && direct_size >= 0" in create
    assert "if (oflags & O_TRUNC) package_probe_mutated(host)" in create
    write = c_function(native, r"WINAPI_EXPORT\(K32, WriteFile, 5\)")
    eof = c_function(native, r"WINAPI_EXPORT\(K32, SetEndOfFile, 1\)")
    assert "if (size) package_probe_mutated(f->host_path)" in write
    assert eof.index("package_probe_mutated(f->host_path)") < eof.index("write_back_released(")
    validation = c_function(native, r"static int damaged_entry_current\([^)]*\)")
    discard = c_function(native, r"static void damaged_discard_snapshot\([^)]*\)")
    for contract in ("entry->path", "entry->identity", "fstat(fd, &before)", "fstat(fd, &after)",
                     "stat(entry->path, &named)", "pread(fd, magic, sizeof magic, 0)", 'memcmp(magic, "DBPF", 4)'):
        assert contract in validation
    for state in ("DAMAGED_INCONCLUSIVE = -1", "DAMAGED_REPAIRED = 0", "DAMAGED_CONFIRMED = 1"):
        assert state in native
    assert "errno == ENOENT ? DAMAGED_REPAIRED : DAMAGED_INCONCLUSIVE" in validation
    assert "got != sizeof magic" in validation and "int verdict = DAMAGED_INCONCLUSIVE" in validation
    uncertain = c_function(writer, r"if \(verdict == DAMAGED_INCONCLUSIVE\)")
    assert "ok = 0" in uncertain and "snapshot[kept++] = snapshot[i]" in uncertain
    assert "damaged_discard_snapshot" not in uncertain, "uncertain evidence must remain retryable"
    assert "FILE *report = ok && count ? fopen" in writer and "if (!ok)" in writer
    assert "damaged_entry_current(&snapshot[i])" in writer
    assert native.count("damaged_entry_current(") == 2, "validation must run only on the report worker"
    assert writer.index("pthread_mutex_unlock(&damaged_lock)") < writer.index("damaged_entry_current(&snapshot[i])") < writer.index("fopen(temporary")
    assert "damaged_discard_snapshot(&snapshot[i])" in writer and "count = kept" in writer
    assert "entry->identity" in discard and "damaged_packages[i].identity" in discard
    assert "damaged_packages[i].identity = *identity" in record and "strdup(path)" in record
    assert "snapshot[i].path = strdup" in writer
    assert "damaged_package_record(" not in probe, "only rejecting enumeration may publish a diagnosis"
    assert "package_prepare(host, -1, &st, NULL) && f->package_scan" in enumeration
    assert "p->damaged_candidate && damaged_metadata_old(&p->checked_stat)" in enumeration
    assert "damaged_package_record(host, st.st_size, p->damaged_magic, 4, &p->checked_stat)" in enumeration
    assert native.count("damaged_package_record(") == 2, "one definition and one rejecting enumeration call"
    assert 'if (saw_dbpf) damaged_package_remove(path)' in probe
    assert "notice_got = actual" in probe, "direct fallback overwrites header even when measurement fails"
    assert "header, notice_got, probe_size" in probe and "p->damaged_candidate = !saw_dbpf" in probe
    assert 'saw_dbpf |= actual >= 4 && !memcmp(header, "DBPF", 4)' in probe
    assert probe.count("notice_got = got") == 2, "both existing buffered probes must track their actual lengths"
    assert "--damaged_count" in remove and "damaged_dirty = 1" in remove and "pthread_cond_signal" in remove
    assert "if (!count) ok = !unlink(destination) || errno == ENOENT" in writer
    assert "success ? 1 : delay >= 150 ? 300 : delay * 2" in retry
    assert "deadline.tv_sec += retry_delay" in writer and "damaged_retry_delay(retry_delay, ok)" in writer
    assert len(re.findall(r"\bopen\s*\(", probe)) == 2, "must reuse the two existing normal/FUSE probe opens"
    assert not re.search(r"\b(?:open|fopen|pread|read)\s*\(", record), "collector must not read/open files"
    assert "pthread_create" in record and "damaged_report_worker" in record
    assert "damaged-packages.txt" in writer and "rename(temporary, destination)" in writer
    assert "while (!damaged_dirty)" in writer and "deadline.tv_sec += retry_delay" in writer
    assert "snapshot[i].size" in writer and r"%s\t%lld\n" in writer
    for root in ("The Sims 2 Legacy/", "The Sims Castaway Stories/"):
        assert root in native
    assert "damaged-packages.shown" in java and 'getInstance("SHA-256")' in java
    import xml.etree.ElementTree as ET
    resources = ROOT / "android/app/res"
    templates = []
    for folder in resources.glob("values*"):
        strings = ET.parse(folder / "strings.xml").getroot()
        value = next(row.text for row in strings if row.get("name") == "damaged_packages_text")
        assert "%1$d" in value and "%2$s" in value
        templates.append(value)
    assert "i<5" in java and "lines.length>200" in java
    assert "worker.execute" in java and "modified<launchedAt" in java
    assert "modified!=reportMtime || size!=reportSize" in java and "Notice notice=cached" in java
    assert java.index("modified!=reportMtime || size!=reportSize") < java.index("Notice fresh=read(report)")
    assert "gameStartedAt<180000 ? 5000 : 60000" in java
    assert "finally { nextPoll=clock.getAsLong()+pollDelay; busy=false; }" in java
    assert "busy=true; nextPoll=" not in java
    assert "pollDelay=pollInterval()" in java and "pollDelay=5000" in java
    assert "pending=null; cached=null; previous=null" in java
    show = activity.split("private void showDamagedPackages(){", 1)[1].split("private volatile boolean modsPresent", 1)[0]
    for gate in ("!firstFrame", "TouchLayer.LOADING", "settingsDialog!=null", "hasWindowFocus()"):
        assert gate in show
    assert "R.style.PortDialog" in show and "settingsDialog.show();damagedPackageNotice.markShown(notice)" in show
    assert "showDamagedPackages();" in activity and "new DamagedPackageNotice(data)" in activity
    assert "extends GameActivity" in (APP / "CastawayActivity.java").read_text(encoding="utf-8")
    native_fixture(native)
    print("PASS stable-metadata rejection-only reports, retraction, bounded retries and cached post-loading notice")
    home = Path(os.environ.get("JAVA_HOME", r"C:\Portable\jdk-24.0.1"))
    suffix = ".exe" if os.name == "nt" else ""
    javac, jvm = (str(home / "bin" / (name + suffix)) for name in ("javac", "java"))
    if not Path(javac).is_file():
        javac, jvm = shutil.which("javac"), shutil.which("java")
    assert javac and jvm, "a JDK is required"
    with tempfile.TemporaryDirectory(prefix="sims2-damaged-") as temporary:
        out = Path(temporary)
        fixture = out / "DamagedPackageNoticeCheck.java"
        expression = show.split("help.setText(", 1)[1].split(");", 1)[0]
        fixture.write_text(FIXTURE.replace("__DIALOG__", expression), encoding="utf-8")
        subprocess.run([javac, "--release", "8", "-encoding", "UTF-8", "-d", str(out),
                        str(APP / "DamagedPackageNotice.java"), str(fixture)], check=True)
        subprocess.run([jvm, "-cp", str(out), "org.sims2.port.DamagedPackageNoticeCheck", str(out / "profile"), *templates],
                       check=True, timeout=30)


if __name__ == "__main__":
    main()
