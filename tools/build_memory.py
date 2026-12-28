"""Resource policy only: cap five jobs to four below five GiB free commit on Windows."""
import ctypes
import os
import shutil
import sys

def commit_free_gib():
    if os.name != 'nt':return float('inf')
    class PerformanceInfo(ctypes.Structure):
        _fields_=[('cb',ctypes.c_ulong),*[(name,ctypes.c_size_t) for name in (
            'CommitTotal','CommitLimit','CommitPeak','PhysicalTotal','PhysicalAvailable','SystemCache',
            'KernelTotal','KernelPaged','KernelNonpaged','PageSize')],
            ('HandleCount',ctypes.c_ulong),('ProcessCount',ctypes.c_ulong),('ThreadCount',ctypes.c_ulong)]
    info=PerformanceInfo();info.cb=ctypes.sizeof(info)
    if not ctypes.windll.psapi.GetPerformanceInfo(ctypes.byref(info),info.cb):
        raise ctypes.WinError()
    return (info.CommitLimit-info.CommitTotal)*info.PageSize/2**30

def compiler_jobs(requested):
    return max(1,min(int(requested),4 if commit_free_gib()<5 else 5))

if __name__=='__main__':
    if shutil.disk_usage('.').free < 15*2**30:raise SystemExit('DISK_RULE: stop before stage below 15 GiB')
    print(compiler_jobs(int(sys.argv[1])))
