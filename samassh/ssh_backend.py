from __future__ import annotations

import json
import posixpath
import shlex
import socket
import stat
import threading
import time
from pathlib import Path

from .config import ActionSpec, Target


class BackendError(RuntimeError):
    pass


class PassphraseRequired(BackendError):
    pass


OVERVIEW_SCRIPT = r"""
import json, os, socket, subprocess, time
def unit_state(unit):
    try:
        r = subprocess.run(["systemctl", "is-active", unit], capture_output=True, text=True)
        return (r.stdout or r.stderr).strip() or "unknown"
    except Exception as exc:
        return "error: " + str(exc)
units = __UNITS__
print(json.dumps({"hostname": socket.gethostname(), "checked_at": time.time(), "services": {unit: unit_state(unit) for unit in units}}))
"""


SNAPSHOT_SCRIPT = r"""
import json, os, socket, time
HZ = os.sysconf("SC_CLK_TCK"); PAGE = os.sysconf("SC_PAGE_SIZE")
def lines(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh: return fh.read().splitlines()
cpu = [int(x) for x in lines("/proc/stat")[0].split()[1:]]
mem = {}
for line in lines("/proc/meminfo"):
    key, _, value = line.partition(":"); parts = value.split()
    if parts: mem[key] = int(parts[0]) * 1024
total = mem.get("MemTotal", 0); available = mem.get("MemAvailable", mem.get("MemFree", 0))
try:
    vfs = os.statvfs("/"); disk_total = vfs.f_blocks * vfs.f_frsize; disk_free = vfs.f_bavail * vfs.f_frsize
except Exception: disk_total = disk_free = 0
loadavg = [float(x) for x in lines("/proc/loadavg")[0].split()[:3]]
uptime = float(lines("/proc/uptime")[0].split()[0])
net_rx = net_tx = 0
for line in lines("/proc/net/dev")[2:]:
    name, _, rest = line.partition(":"); fields = rest.split()
    if name.strip() != "lo" and len(fields) >= 9: net_rx += int(fields[0]); net_tx += int(fields[8])
disk_read = disk_write = 0
for name in os.listdir("/sys/block"):
    if name.startswith(("loop", "ram", "zram", "fd", "sr")): continue
    try:
        f = lines("/sys/block/" + name + "/stat")[0].split(); disk_read += int(f[2]) * 512; disk_write += int(f[6]) * 512
    except Exception: pass
procs = []
for pid in os.listdir("/proc"):
    if not pid.isdigit(): continue
    try:
        raw = lines("/proc/" + pid + "/stat")[0]; l = raw.find("("); r = raw.rfind(")"); comm = raw[l + 1:r]; rest = raw[r + 2:].split()
        ticks = int(rest[11]) + int(rest[12]); rss = int(rest[21]) * PAGE
        io_r = io_w = 0
        try:
            for row in lines("/proc/" + pid + "/io"):
                if row.startswith("read_bytes:"): io_r = int(row.split()[1])
                elif row.startswith("write_bytes:"): io_w = int(row.split()[1])
        except Exception: pass
        cmd = ""
        try:
            with open("/proc/" + pid + "/cmdline", "rb") as fh: cmd = fh.read().replace(b"\x00", b" ").decode("utf-8", "replace").strip()
        except Exception: pass
        procs.append({"pid": int(pid), "name": comm, "cmdline": cmd[:240], "ticks": ticks, "rss": rss, "read_bytes": io_r, "write_bytes": io_w})
    except Exception: pass
print(json.dumps({"ts": time.time(), "hostname": socket.gethostname(), "cpu": {"total": sum(cpu), "idle": cpu[3] + (cpu[4] if len(cpu) > 4 else 0)},
    "memory": {"total": total, "available": available}, "disk": {"total": disk_total, "free": disk_free}, "disk_io": {"read": disk_read, "write": disk_write},
    "network": {"rx": net_rx, "tx": net_tx}, "loadavg": loadavg, "uptime": uptime, "processes": procs}))
"""


class SSHBackend:
    """Generic Linux/OpenSSH adapter. It knows nothing about any particular product or website."""

    def __init__(self, target: Target):
        self.target = target
        self._client = None
        self._sftp = None
        self._lock = threading.RLock()

    def is_connected(self) -> bool:
        transport = self._client.get_transport() if self._client is not None else None
        return bool(transport and transport.is_active())

    def close(self) -> None:
        with self._lock:
            for item in (self._sftp, self._client):
                try:
                    if item is not None:
                        item.close()
                except Exception:
                    pass
            self._sftp = self._client = None

    def connect(self, passphrase: str | None = None) -> None:
        import paramiko
        key_path = Path(self.target.key_path).expanduser()
        if not key_path.is_file():
            raise BackendError(f"SSH key not found: {key_path}")
        key = None
        last = None
        for kind in (paramiko.Ed25519Key, paramiko.RSAKey, paramiko.ECDSAKey):
            try:
                key = kind.from_private_key_file(str(key_path), password=passphrase or None)
                break
            except paramiko.PasswordRequiredException as exc:
                raise PassphraseRequired("The SSH key needs a passphrase.") from exc
            except (paramiko.SSHException, ValueError) as exc:
                last = exc
        if key is None:
            raise BackendError(f"Could not read the SSH key: {last}")
        with self._lock:
            self.close()
            client = paramiko.SSHClient()
            known = Path.home() / ".ssh" / "known_hosts"
            try:
                if known.exists():
                    client.load_host_keys(str(known))
                client.set_missing_host_key_policy(paramiko.RejectPolicy())
                client.connect(self.target.host, port=int(self.target.port), username=self.target.username, pkey=key,
                               timeout=10, auth_timeout=15, banner_timeout=10, look_for_keys=False, allow_agent=False)
                client.get_transport().set_keepalive(30)
                sftp = client.open_sftp()
            except paramiko.BadHostKeyException as exc:
                client.close()
                raise BackendError("Host key mismatch; refusing to connect.") from exc
            except paramiko.AuthenticationException as exc:
                client.close()
                raise BackendError("SSH authentication failed.") from exc
            except Exception as exc:
                client.close()
                raise BackendError(f"Cannot connect: {exc}") from exc
            self._client, self._sftp = client, sftp

    def _require(self) -> None:
        if not self.is_connected() or self._sftp is None:
            raise BackendError("Not connected to a target.")

    def _run(self, command: str, stdin_text: str | None = None, timeout: float = 20) -> tuple[int, str, str]:
        with self._lock:
            self._require()
            try:
                stdin, stdout, stderr = self._client.exec_command(command, timeout=timeout)
                if stdin_text is not None:
                    stdin.write(stdin_text); stdin.flush(); stdin.channel.shutdown_write()
                out = stdout.read().decode("utf-8", "replace"); err = stderr.read().decode("utf-8", "replace")
                return stdout.channel.recv_exit_status(), out, err
            except socket.timeout as exc:
                raise BackendError("Remote command timed out.") from exc
            except Exception as exc:
                if self.is_connected():
                    raise BackendError(str(exc)) from exc
                raise BackendError("SSH connection closed.") from exc

    def _run_python(self, script: str, timeout: float = 20) -> str:
        code, out, err = self._run("python3 -", script, timeout)
        if code != 0:
            raise BackendError((err or out).strip() or f"Remote Python exited {code}")
        return out.strip()

    def fetch_overview(self) -> dict:
        script = OVERVIEW_SCRIPT.replace("__UNITS__", json.dumps(self.target.services))
        return json.loads(self._run_python(script, 15))

    def fetch_snapshot(self) -> dict:
        return json.loads(self._run_python(SNAPSHOT_SCRIPT, 20))

    def run_action(self, action: ActionSpec) -> dict:
        started = time.time()
        code, out, err = self._run(action.command, timeout=120)
        return {"exit_code": code, "stdout": out[-12000:], "stderr": err[-12000:], "duration_s": round(time.time() - started, 3), "command": action.command}

    def list_dir(self, path: str) -> list[dict]:
        normalized = posixpath.normpath(path)
        if not normalized.startswith("/"):
            raise BackendError("Path must be absolute.")
        with self._lock:
            self._require()
            try:
                attrs = self._sftp.listdir_attr(normalized)
            except OSError as exc:
                raise BackendError(str(exc)) from exc
        out = []
        for attr in attrs:
            mode = attr.st_mode or 0
            is_dir = stat.S_ISDIR(mode) or (stat.S_ISLNK(mode) and self._is_dir(posixpath.join(normalized, attr.filename)))
            out.append({"name": attr.filename, "path": posixpath.join(normalized, attr.filename), "is_dir": is_dir,
                        "size": 0 if is_dir else int(attr.st_size or 0), "mtime": float(attr.st_mtime or 0)})
        out.sort(key=lambda item: (not item["is_dir"], item["name"].lower()))
        return out

    def _is_dir(self, path: str) -> bool:
        try:
            with self._lock:
                return stat.S_ISDIR(self._sftp.stat(path).st_mode or 0)
        except OSError:
            return False

    def read_file(self, path: str, max_bytes: int = 264000) -> bytes:
        with self._lock:
            self._require()
            try:
                attr = self._sftp.stat(path)
                if not stat.S_ISREG(attr.st_mode or 0):
                    raise BackendError("Not a regular file.")
                with self._sftp.open(path, "rb") as fh:
                    # Read one byte past the preview limit so the caller can report
                    # truncation accurately without assuming a file fits in memory.
                    return fh.read(max_bytes)
            except BackendError:
                raise
            except OSError as exc:
                raise BackendError(str(exc)) from exc
