"""Observe only DNS question names on one Windmill service's loopback."""

from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import signal
import socket
import struct
import sys
from time import monotonic

RESOLVER = socket.inet_aton("127.0.0.11")
INTERNAL = {"windmill-db", "windmill-server"}
CONTROL = {"windmill-db", "probe.example.invalid"}
WORKLOAD = {"deployment", "manual", "scheduled"}


def question(packet):
    if len(packet) < 20 or packet[0] >> 4 != 4 or packet[16:20] != RESOLVER:
        return None
    header = (packet[0] & 15) * 4
    if packet[9] != socket.IPPROTO_UDP or len(packet) < header + 20:
        raise ValueError("unsupported loopback resolver transport or truncated header")
    dns = packet[header + 8:]
    _, flags, questions = struct.unpack_from("!HHH", dns)
    if flags & 0x8000:
        return None
    if questions != 1:
        raise ValueError("unexpected loopback DNS question count")
    position = 12
    labels = []
    while position < len(dns):
        length = dns[position]
        position += 1
        if length == 0 and labels and position + 4 <= len(dns):
            return ".".join(labels).lower()
        label = dns[position:position + length]
        if not 0 < length <= 63 or len(label) != length or not re.fullmatch(rb"[a-zA-Z0-9_-]+", label):
            break
        labels.append(label.decode("ascii"))
        position += length
        if position > 266:
            break
    raise ValueError("malformed loopback DNS question")


def main():
    work, service = Path(sys.argv[1]), sys.argv[2]
    stream = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(0x0800))
    stream.setsockopt(263, 23, 1)  # SOL_PACKET, PACKET_IGNORE_OUTGOING
    stream.setsockopt(socket.SOL_SOCKET, 33, 2 * 1024 * 1024)  # SO_RCVBUFFORCE
    stream.bind(("lo", 0))
    stream.settimeout(0.1)
    queries = defaultdict(Counter)
    deadline = None
    calibrated = False

    def stop(*_):
        nonlocal deadline
        deadline = monotonic() + 1

    signal.signal(signal.SIGTERM, stop)
    (work / f"dns-{service}.ready").touch(exist_ok=False)
    while deadline is None or monotonic() < deadline:
        try:
            packet = stream.recv(1024)
        except TimeoutError:
            if deadline is not None:
                break
            continue
        name = question(packet)
        if name is None:
            continue
        phase = (work / "dns-phase").read_text().strip()
        if phase == "controls":
            if name in CONTROL:
                queries[phase][name] += 1
            if not calibrated and CONTROL <= queries[phase].keys():
                (work / f"dns-{service}.calibrated").touch(exist_ok=False)
                calibrated = True
        elif phase in WORKLOAD:
            if name not in INTERNAL:
                raise SystemExit(f"STOP: {service} {phase} requested a non-lab DNS name {name}")
            queries[phase][name] += 1
        else:
            raise SystemExit("unexpected DNS observation phase")
    _, drops = struct.unpack("=II", stream.getsockopt(263, 6, 8))  # PACKET_STATISTICS
    if not calibrated or drops:
        raise SystemExit(f"STOP: {service} loopback control incomplete or drops={drops}")
    (work / f"dns-{service}.json").write_text(json.dumps(queries))
    print(f"{service} loopback DNS questions {json.dumps(queries, sort_keys=True)} drops={drops}", flush=True)


if __name__ == "__main__":
    main()
