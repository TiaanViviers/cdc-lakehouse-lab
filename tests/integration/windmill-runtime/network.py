"""Probe the actual service network namespace after bridge preflight."""

import errno
import socket
import sys


def main():
    address4, address6, port = sys.argv[1:]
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


if __name__ == "__main__":
    main()
