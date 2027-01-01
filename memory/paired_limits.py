"""Install per-process limits before reading input for the fixed paired worker."""
from pathlib import Path
import runpy
import sys

CPU_SECONDS = 3
MEMORY_BYTES = 256 * 1024 * 1024
WALL_SECONDS = 10
SETUP_FAILED = 71
OUT_OF_MEMORY = 72


def windows_limits():
    import ctypes as c
    from ctypes.wintypes import BOOL, DWORD, HANDLE

    class Basic(c.Structure):
        _fields_ = [
            ("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", DWORD),
            ("minimum", c.c_size_t), ("maximum", c.c_size_t), ("active", DWORD),
            ("affinity", c.c_size_t), ("priority", DWORD), ("scheduling", DWORD),
        ]

    class Extended(c.Structure):
        _fields_ = [
            ("basic", Basic), ("io", c.c_uint64 * 6), ("process_memory", c.c_size_t),
            ("job_memory", c.c_size_t), ("peak_process", c.c_size_t), ("peak_job", c.c_size_t),
        ]

    api = c.WinDLL("kernel32", use_last_error=True)
    api.CreateJobObjectW.argtypes = [c.c_void_p, c.c_wchar_p]
    api.CreateJobObjectW.restype = HANDLE
    api.SetInformationJobObject.argtypes = [HANDLE, c.c_int, c.c_void_p, DWORD]
    api.SetInformationJobObject.restype = BOOL
    api.GetCurrentProcess.argtypes = []
    api.GetCurrentProcess.restype = HANDLE
    api.AssignProcessToJobObject.argtypes = [HANDLE, HANDLE]
    api.AssignProcessToJobObject.restype = BOOL
    job = api.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    config = Extended()
    # JOB_OBJECT_LIMIT_PROCESS_TIME | JOB_OBJECT_LIMIT_PROCESS_MEMORY
    config.basic.flags = 0x2 | 0x100
    config.basic.process_time = CPU_SECONDS * 10_000_000
    config.process_memory = MEMORY_BYTES
    if not api.SetInformationJobObject(job, 9, c.byref(config), c.sizeof(config)):
        raise c.WinError(c.get_last_error())
    if not api.AssignProcessToJobObject(job, api.GetCurrentProcess()):
        raise c.WinError(c.get_last_error())
    # This one-shot child owns the handle until process exit.


def install():
    if sys.platform == "win32":
        windows_limits()
    elif sys.platform.startswith("linux"):
        import resource
        for kind, cap in [(resource.RLIMIT_AS, MEMORY_BYTES), (resource.RLIMIT_CPU, CPU_SECONDS)]:
            soft, hard = resource.getrlimit(kind)
            bound = min(x for x in (cap, soft, hard) if x != resource.RLIM_INFINITY)
            resource.setrlimit(kind, (bound, bound))
    else:
        raise OSError("Unsupported quota platform")


def main():
    try:
        install()
    except (OSError, ValueError, ImportError):
        return SETUP_FAILED
    try:
        name = "paired_median.py" if sys.argv[1:] == ["--median"] else "paired_worker.py"
        runpy.run_path(str(Path(__file__).with_name(name)), run_name="__main__")
    except MemoryError:
        return OUT_OF_MEMORY
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
