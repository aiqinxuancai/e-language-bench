"""Run one console case in a new Windows job, with bounded stdout and stderr."""

from __future__ import annotations

import ctypes as c
import os
import subprocess
import tempfile
import threading
import time
from pathlib import Path


def normalize(data: bytes) -> str:
    return data.decode("gbk").replace("\r\r\n", "\n").replace("\r\n", "\n").rstrip("\n")


class Limits(c.Structure):
    _fields_ = [
        ("process_cpu", c.c_longlong),
        ("job_cpu", c.c_longlong),
        ("flags", c.c_uint32),
        ("minimum", c.c_size_t),
        ("maximum", c.c_size_t),
        ("active", c.c_uint32),
        ("affinity", c.c_size_t),
        ("priority", c.c_uint32),
        ("schedule", c.c_uint32),
        ("io", c.c_uint64 * 6),
        ("memory", c.c_size_t),
        ("job_memory", c.c_size_t),
        ("peak", c.c_size_t),
        ("peak_job", c.c_size_t),
    ]


def run_case(
    exe: Path, argv=(), *, seconds=5, memory_mb=256, output_limit=65536, files=None, stdin=b"", cpu_seconds=5
) -> dict:
    import _winapi as win
    import msvcrt

    kernel = c.WinDLL("kernel32", use_last_error=True)
    handle = c.c_void_p
    kernel.CreateJobObjectW.restype = handle
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise c.WinError(c.get_last_error())
    try:
        # KILL_ON_JOB_CLOSE, PROCESS_MEMORY, ACTIVE_PROCESS, PROCESS_TIME
        limits = Limits(flags=0x210A, active=1, memory=memory_mb << 20, process_cpu=cpu_seconds * 10_000_000)
        if not kernel.SetInformationJobObject(handle(job), 9, c.byref(limits), c.sizeof(limits)):
            raise c.WinError(c.get_last_error())
        with tempfile.TemporaryDirectory(prefix="elang-case-") as folder:
            for name, value in (files or {}).items():
                if Path(name).name != name or ":" in name or name in ("", ".", ".."):
                    raise ValueError("invalid input filename")
                (Path(folder) / name).write_bytes(value.encode("gbk"))
            env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR") if k in os.environ}
            env.update(TEMP=folder, TMP=folder)
            with open(os.devnull, "rb") as empty:
                if stdin:
                    # Only conformance probes supply pipe input.
                    src, send = os.pipe()
                    os.write(send, stdin)
                    os.close(send)
                else:
                    src = os.dup(empty.fileno())
            out, dst = os.pipe()
            err, log = os.pipe()
            child = [msvcrt.get_osfhandle(fd) for fd in (src, dst, log)]
            process = thread = None
            try:
                info = subprocess.STARTUPINFO()
                info.dwFlags = subprocess.STARTF_USESTDHANDLES
                info.hStdInput, info.hStdOutput, info.hStdError = child
                info.lpAttributeList = {"handle_list": child}
                for h in child:
                    os.set_handle_inheritable(h, True)
                exe = exe.resolve(strict=True)
                process, thread, _, _ = win.CreateProcess(
                    str(exe),
                    subprocess.list2cmdline([str(exe), *map(str, argv)]),
                    None,
                    None,
                    True,
                    subprocess.CREATE_NO_WINDOW | 4,
                    env,
                    folder,
                    info,
                )
            except BaseException:
                os.close(out)
                os.close(err)
                raise
            finally:
                for fd in (src, dst, log):
                    os.close(fd)

            overflow = threading.Event()
            chunks = [bytearray(), bytearray()]

            def drain(fd, target):
                with os.fdopen(fd, "rb", buffering=0) as stream:
                    while data := stream.read(8192):
                        left = output_limit - len(target)
                        target.extend(data[:left])
                        if len(data) > left:
                            overflow.set()
                            kernel.TerminateJobObject(handle(job), 1)
                            break

            readers = [threading.Thread(target=drain, args=(fd, buf)) for fd, buf in zip((out, err), chunks)]
            for reader in readers:
                reader.start()
            start = time.monotonic()
            try:
                if not kernel.AssignProcessToJobObject(handle(job), handle(process)):
                    raise c.WinError(c.get_last_error())
                if kernel.ResumeThread(handle(thread)) == -1:
                    raise c.WinError(c.get_last_error())
                timeout = win.WaitForSingleObject(process, max(1, int(seconds * 1000))) == win.WAIT_TIMEOUT
                if timeout:
                    kernel.TerminateJobObject(handle(job), 1)
                    win.WaitForSingleObject(process, 2000)
                code = win.GetExitCodeProcess(process)
            finally:
                if win.WaitForSingleObject(process, 0) == win.WAIT_TIMEOUT:
                    win.TerminateProcess(process, 1)
                    win.WaitForSingleObject(process, 2000)
                win.CloseHandle(thread)
                win.CloseHandle(process)
                for reader in readers:
                    reader.join()
            status = (
                "output_limit"
                if overflow.is_set()
                else "timeout"
                if timeout
                else "crash"
                if code >= 0xC0000000
                else "ok"
            )
            try:
                stdout = normalize(bytes(chunks[0]))
            except UnicodeDecodeError:
                stdout = ""
                if status == "ok":
                    status = "invalid_gbk"
            return {
                "status": status,
                "stdout": stdout,
                "stderr": chunks[1].decode("gbk", "replace"),
                "raw_hex": chunks[0].hex(),
                "exit_code": code,
                "elapsed_ms": round((time.monotonic() - start) * 1000),
            }
    finally:
        win.CloseHandle(job)
