"""Probe the actual service network namespace after bridge preflight."""

import errno
import socket
import struct
import sys


def dns_control():
    for name, acceptable in (("windmill-db", {0}), ("probe.example.invalid", {2, 3, 5})):
        labels = b"".join(bytes([len(label)]) + label.encode("ascii") for label in name.split("."))
        query = struct.pack("!6H", 0x4410, 0x100, 1, 0, 0, 0) + labels + b"\0\0\1\0\1"
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as resolver:
            resolver.settimeout(2)
            resolver.sendto(query, ("127.0.0.11", 53))
            reply, peer = resolver.recvfrom(512)
        txid, flags, _, answers = struct.unpack_from("!4H", reply)
        rcode = flags & 0xf
        if peer != ("127.0.0.11", 53) or txid != 0x4410 or rcode not in acceptable:
            raise SystemExit("unexpected delegated DNS reply")
        if not answers and rcode == 0:
            raise SystemExit("internal DNS control returned no answers")
        print(f"Loopback resolver control {name}: rcode={rcode} answers={answers}")


def main():
    if sys.argv[1:] == ["--dns-control"]:
        dns_control()
        return
    address4, address6, port, *controls = sys.argv[1:]
    for family, peer, outside in (
        (socket.AF_INET, address4, "192.0.2.1"),
        (socket.AF_INET6, address6, "2001:db8::1"),
    ):
        with socket.socket(family, socket.SOCK_STREAM) as connection:
            connection.settimeout(1)
            connection.connect((peer, int(port)))
        with socket.socket(family, socket.SOCK_STREAM) as connection:
            connection.settimeout(1)
            error = connection.connect_ex((outside, 443))
            if error not in {errno.ENETUNREACH, errno.EHOSTUNREACH, errno.EACCES, errno.ETIMEDOUT}:
                raise SystemExit(f"{family.name} off-link denial unexpected errno {error}")
            print(f"{family.name} local TCP passed; off-link TCP denied {errno.errorcode[error]}")
    if controls == ["--dns-control"]:
        dns_control()


if __name__ == "__main__":
    main()
