"""Run one verification command in an owned process tree with a deadline."""
import ctypes
from contextlib import ExitStack
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time


MEMORY_SCOPE = 'owned_command_tree_including_launcher'
MEMORY_METHOD = 'windows_job_lifetime_commit_peaks'


def unavailable_memory(reason, method=None):
    return dict(available=False, scope=MEMORY_SCOPE, method=method,
                peak_process_commit_bytes=None, peak_job_commit_bytes=None, reason=reason)


class WindowsJob:
    """The launcher waits for stdin until it belongs to this kill-on-close job."""
    def __init__(self):
        from ctypes import wintypes as w

        class Basic(ctypes.Structure):
            _fields_ = [('process_time', ctypes.c_int64), ('job_time', ctypes.c_int64),
                        ('flags', w.DWORD), ('min_working_set', ctypes.c_size_t),
                        ('max_working_set', ctypes.c_size_t), ('active', w.DWORD),
                        ('affinity', ctypes.c_size_t), ('priority', w.DWORD), ('scheduling', w.DWORD)]

        class Limits(ctypes.Structure):
            _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6),
                        ('process_memory', ctypes.c_size_t), ('job_memory', ctypes.c_size_t),
                        ('peak_process', ctypes.c_size_t), ('peak_job', ctypes.c_size_t)]

        self.limits_type = Limits
        self.api = ctypes.WinDLL('kernel32', use_last_error=True)
        self.api.CreateJobObjectW.argtypes = [ctypes.c_void_p, w.LPCWSTR]
        self.api.CreateJobObjectW.restype = w.HANDLE
        self.api.SetInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
        self.api.SetInformationJobObject.restype = w.BOOL
        self.api.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
        self.api.AssignProcessToJobObject.restype = w.BOOL
        self.api.CloseHandle.argtypes = [w.HANDLE]
        self.api.CloseHandle.restype = w.BOOL
        self.api.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]
        self.api.TerminateJobObject.restype = w.BOOL
        self.api.QueryInformationJobObject.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p]
        self.api.QueryInformationJobObject.restype = w.BOOL
        self.api.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
        self.api.OpenProcess.restype = w.HANDLE
        self.api.IsProcessInJob.argtypes = [w.HANDLE, w.HANDLE, ctypes.POINTER(w.BOOL)]
        self.api.IsProcessInJob.restype = w.BOOL
        self.api.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
        self.api.WaitForSingleObject.restype = w.DWORD
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = Limits()
        limits.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.api.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            self.close()
            raise ctypes.WinError(ctypes.get_last_error())

    def assign(self, process):
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise ctypes.WinError(ctypes.get_last_error())

    def memory(self):
        limits = self.limits_type()
        if not self.api.QueryInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits), None):
            return unavailable_memory('Windows job memory query failed', MEMORY_METHOD)
        if not limits.peak_process or not limits.peak_job:
            return unavailable_memory('Windows job memory peaks were not recorded', MEMORY_METHOD)
        return dict(available=True, scope=MEMORY_SCOPE, method=MEMORY_METHOD,
                    peak_process_commit_bytes=limits.peak_process,
                    peak_job_commit_bytes=limits.peak_job, reason=None)

    def owned_handles(self, deadline):
        """Pin only current members of this job; PIDs alone can be reused."""
        from ctypes import wintypes as w
        capacity = 32
        while capacity <= 65536 and time.monotonic() < deadline:
            buffer = ctypes.create_string_buffer(8 + ctypes.sizeof(ctypes.c_size_t)*capacity)
            if self.api.QueryInformationJobObject(self.handle, 3, buffer, len(buffer), None):
                count = ctypes.c_uint32.from_buffer(buffer, 4).value
                assigned = ctypes.c_uint32.from_buffer(buffer).value
                if count > capacity:
                    return [], False
                if assigned > count:
                    capacity = max(capacity*2, assigned)
                    continue
                handles = []; complete = True
                for pid in (ctypes.c_size_t*count).from_buffer(buffer, 8):
                    if time.monotonic() >= deadline:
                        return handles, False
                    handle = self.api.OpenProcess(0x100000 | 0x1000, False, pid)  # SYNCHRONIZE | QUERY_LIMITED_INFORMATION
                    if not handle:
                        # A member may have exited between enumeration and open.
                        complete = complete and ctypes.get_last_error() == 87
                        continue
                    member = w.BOOL()
                    if self.api.IsProcessInJob(handle, self.handle, ctypes.byref(member)) and member.value:
                        handles.append(handle)
                    else:
                        complete = False
                        self.api.CloseHandle(handle)
                return handles, complete
            if ctypes.get_last_error() != 234:  # ERROR_MORE_DATA: the job grew during enumeration.
                return [], False
            capacity *= 2
        return [], False

    def close(self, observe_memory=False):
        memory = unavailable_memory('Owned process cleanup was not observed complete', MEMORY_METHOD)
        if self.handle:
            # Active count can reach zero before terminated descendants release
            # their current-directory handles. Also wait on pinned process
            # handles, within the same cleanup deadline, before file cleanup.
            accounting = (ctypes.c_uint64 * 6)()
            deadline = time.monotonic() + 3
            handles, complete = self.owned_handles(deadline)
            try:
                self.api.TerminateJobObject(self.handle, 125)
                while time.monotonic() < deadline:
                    if not self.api.QueryInformationJobObject(self.handle, 1, ctypes.byref(accounting), ctypes.sizeof(accounting), None):
                        break
                    active = ctypes.cast(ctypes.byref(accounting, 40), ctypes.POINTER(ctypes.c_uint32))[0]
                    if active == 0:
                        for handle in handles:
                            remaining = max(0, int((deadline-time.monotonic())*1000))
                            complete = self.api.WaitForSingleObject(handle, remaining) == 0 and complete
                        if observe_memory and complete:
                            # Read lifetime peaks before releasing the job. Its
                            # children may all have exited between observations.
                            memory = self.memory()
                        break
                    time.sleep(.01)
            finally:
                for handle in handles:
                    self.api.CloseHandle(handle)
                self.api.CloseHandle(self.handle)
                self.handle = None
        return memory if observe_memory else None


def wait_for_group_exit(pgid):
    """Wait for signalled group members to finish their last filesystem work."""
    deadline = time.monotonic() + 3
    while True:
        try:
            os.killpg(pgid, 0)
        except ProcessLookupError:
            return
        except PermissionError:
            if sys.platform != 'darwin':
                raise
        if sys.platform == 'darwin':
            # Darwin can return EPERM while a killed child awaits reaping.
            # A live member must still finish even when the probe was denied.
            table = subprocess.check_output(['/bin/ps', '-axo', 'pgid=,state='])
            if not any(int(group) == pgid and not state.startswith(b'Z')
                       for group, state in (line.split() for line in table.splitlines() if line.strip())):
                return
        elif sys.platform.startswith('linux'):
            # An init process can retain zombies, which still have a group ID.
            # Their file descriptors are closed and they cannot run again.
            for path in Path('/proc').iterdir():
                if not path.name.isdecimal():
                    continue
                try:
                    if os.getpgid(int(path.name)) != pgid:
                        continue
                    # The parenthesized command name can itself contain ')'.
                    fields = (path / 'stat').read_bytes().rsplit(b')', 1)[1].split()
                except (FileNotFoundError, ProcessLookupError):
                    continue
                except PermissionError:
                    break  # Cannot confirm this member has finished.
                if int(fields[2]) == pgid and fields[0] not in (b'Z', b'X'):
                    break
            else:
                return
        if time.monotonic() >= deadline:
            raise TimeoutError('Owned process group did not finish cleanup within three seconds')
        time.sleep(.01)


def run(argv, root, timeout=None, env=None, observe_memory=False, *, separate_stderr=False):
    """Return captured output/status; timeout never grants a passing result.

    Close the entire owned tree even on ordinary completion (fixtures must clean
    up their own persistent workers). Signals target the owned job or group.
    Optional memory covers the whole command tree, including this Python launcher
    and client, through cleanup. It is not an engine-only or resident-set metric.
    """
    started = time.monotonic()
    if timeout is not None and timeout <= 0:
        result = dict(status='deferred', seconds=0, output='', exit_code=None)
        if observe_memory:
            result['memory'] = unavailable_memory('Command was not started')
        return result
    job = WindowsJob() if os.name == 'nt' else None
    memory = unavailable_memory('Owned process tree commit peaks are unavailable on this platform')
    process = None
    with ExitStack() as files:
        output = files.enter_context(tempfile.TemporaryFile())
        error = files.enter_context(tempfile.TemporaryFile()) if separate_stderr else subprocess.STDOUT
        try:
            # The stdlib launcher only waits for containment and starts argv.
            # Python workloads run their own site initialization with their original flags.
            process = subprocess.Popen([sys.executable, '-S', str(Path(__file__).resolve()), '--child'],
                                       cwd=root, env=env, stdin=subprocess.PIPE, stdout=output,
                                       stderr=error, start_new_session=os.name != 'nt',
                                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
            if job:
                job.assign(process)
            process.stdin.write(json.dumps(argv).encode('utf-8'))
            process.stdin.close()
            try:
                code = process.wait(timeout=max(.001, timeout - (time.monotonic() - started)) if timeout is not None else None)
                status = 'passed' if code == 0 else 'failed'
            except subprocess.TimeoutExpired:
                status, code = 'deferred', None
        finally:
            if job:
                memory = job.close(observe_memory=observe_memory)
            elif process:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    if sys.platform != 'darwin':
                        raise
                    # Confirm that no live group member remains after reaping below.
            if process:
                if process.poll() is None:
                    process.kill()
                process.wait(timeout=5)
                if process.stdin and not process.stdin.closed:
                    process.stdin.close()
                if not job:
                    wait_for_group_exit(process.pid)
        # unittest writes its verbose status and count on stderr. A test can
        # print between those writes. Keep complete lines from both streams.
        parts = []
        for captured in ([error, output] if separate_stderr else [output]):
            captured.seek(0)
            data = captured.read().decode('utf-8', 'replace')
            if data:
                parts.append(data)
        result = dict(status=status, exit_code=code, seconds=time.monotonic() - started,
                      output='\n'.join(parts))
        if observe_memory:
            result['memory'] = memory
        return result


if __name__ == '__main__':
    if sys.argv[1:] != ['--child']:
        raise SystemExit('Internal verification launcher')
    command = json.loads(sys.stdin.buffer.read())
    raise SystemExit(subprocess.call(command))
