"""Inline Python step for the offline Windmill runtime experiment."""

import hashlib
import os
from pathlib import Path
import resource
import sys


def payload():
    with open(sys.executable, "rb") as interpreter:
        interpreter_sha256 = hashlib.file_digest(interpreter, "sha256").hexdigest()
    return {
        "total": sum((4, 11, 27)),
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "python_sha256": interpreter_sha256,
    }


def main():
    cgroup = Path("/sys/fs/cgroup")
    with open("/proc/self/status", encoding="ascii") as status:
        process = dict(line.split(":", 1) for line in status if ":" in line)
    return {
        **payload(),
        "pid": os.getpid(),
        "pid_namespace": os.readlink("/proc/self/ns/pid"),
        "user_namespace": os.readlink("/proc/self/ns/user"),
        "net_namespace": os.readlink("/proc/self/ns/net"),
        "process_namespace_pids": list(map(int, process["NSpid"].split())),
        "no_new_privileges": int(process["NoNewPrivs"]),
        "seccomp": int(process["Seccomp"]),
        "nofile": list(resource.getrlimit(resource.RLIMIT_NOFILE)),
        "cgroup_inode": cgroup.stat().st_ino,
        "cgroup": {name: (cgroup / name).read_text().strip() for name in (
            "cpu.max", "memory.max", "memory.swap.max", "pids.max"
        )},
    }
