"""Inline Python step for the offline Windmill runtime experiment."""

import hashlib
import os
import sys


def main():
    with open(sys.executable, "rb") as interpreter:
        interpreter_sha256 = hashlib.file_digest(interpreter, "sha256").hexdigest()
    return {
        "total": sum((4, 11, 27)),
        "python_version": ".".join(map(str, sys.version_info[:3])),
        "python_sha256": interpreter_sha256,
        "pid": os.getpid(),
        "pid_namespace": os.readlink("/proc/self/ns/pid"),
    }
