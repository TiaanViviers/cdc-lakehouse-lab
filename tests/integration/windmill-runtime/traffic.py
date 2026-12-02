"""Count packets and socket attempts in the disconnected guest. Retain no payload."""

from collections import Counter, defaultdict
import ipaddress
import json
import os
from pathlib import Path
import re
import selectors
import signal
import socket
import struct
import sys
from time import monotonic

SOCKET_EVENT = re.compile(
    r"\b(?:connect|sendto|sendmsg): .*family=(\d+) port=(0x[\da-f]+) "
    r"v4=(0x[\da-f]+) a=(0x[\da-f]+) b=(0x[\da-f]+) c=(0x[\da-f]+) d=(0x[\da-f]+)"
)
DNS = ipaddress.ip_address("127.0.0.11")
LOCAL_MULTICAST = ipaddress.ip_network("ff02::/16")
JOB_PHASES = {"deployment", "manual", "scheduled"}
CONTROL_PHASES = {"observer-controls", "worker-controls", "replacement-controls"}
PHASES = {"server-startup", "worker-startup", "replacement", "retention", *JOB_PHASES, *CONTROL_PHASES}


def local_to(address, subnets):
    return (address.version == 6 and (address.is_link_local or address in LOCAL_MULTICAST)
            or any(address in subnet for subnet in subnets))


def socket_destination(line):
    match = SOCKET_EVENT.search(line)
    if not match:
        raise ValueError("unrecognized socket trace event")
    family, port, v4, *v6 = match.groups()
    address = ipaddress.ip_address(struct.pack("=I", int(v4, 16)) if family == "2"
                                   else struct.pack("=4I", *(int(word, 16) for word in v6)))
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    return address, socket.ntohs(int(port, 16))


def main():
    ready, trace_instance = map(Path, sys.argv[1:])
    selector = selectors.DefaultSelector()
    packets = Counter()
    attempts = defaultdict(Counter)
    bridges = {}
    for line in sys.stdin:
        interface, *ranges = line.split()
        bridges[interface] = [ipaddress.ip_network(item) for item in ranges]
    if len(bridges) != 3:
        raise SystemExit("missing internal bridge capture")
    subnets = [network for bridge in bridges.values() for network in bridge]
    # The master alone mostly sees traffic addressed to the guest. Include
    # its guest-side ports to observe traffic switched between containers.
    stream = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(3))
    # Measure container-originated frames as they arrive on guest-side veths.
    # SO_RCVBUFFORCE applies only to this observer, not to guest sysctls.
    stream.setsockopt(263, 23, 1)  # SOL_PACKET, PACKET_IGNORE_OUTGOING
    stream.setsockopt(socket.SOL_SOCKET, 33, 2 * 1024 * 1024)  # SO_RCVBUFFORCE
    stream.setblocking(False)
    selector.register(stream, selectors.EVENT_READ)
    interfaces = Path("/sys/class/net")
    trace = os.open(trace_instance / "trace_pipe", os.O_RDONLY | os.O_NONBLOCK)
    selector.register(trace, selectors.EVENT_READ)
    phase = "server-startup"
    buffered = b""
    stop_deadline = None
    diagnostics = defaultdict(set)

    def stop(*_):
        nonlocal stop_deadline
        stop_deadline = monotonic() + 1

    signal.signal(signal.SIGTERM, stop)
    with ready.open("x") as output:
        output.write("ready\n")
    while stop_deadline is None or monotonic() < stop_deadline:
        events = selector.select(timeout=0.1)
        if stop_deadline is not None and not events:
            break
        for key, _ in events:
            if key.fileobj == trace:
                try:
                    chunk = os.read(trace, 65536)
                except BlockingIOError:
                    continue
                for raw in (buffered + chunk).splitlines(keepends=True):
                    if not raw.endswith(b"\n"):
                        buffered = raw
                        break
                    buffered = b""
                    line = raw.decode("ascii")
                    if "EXP034:" in line:
                        phase = line.rsplit("EXP034:", 1)[1].strip()
                        if phase not in PHASES:
                            raise SystemExit("invalid traffic phase")
                        attempts[phase]
                    elif re.search(r"\b(?:connect|sendto|sendmsg): ", line):
                        address, port = socket_destination(line)
                        if address == DNS and port == 53:
                            kind = "delegated_dns"
                        elif address.is_loopback:
                            kind = "loopback"
                        elif local_to(address, subnets):
                            kind = f"internal_ipv{address.version}"
                        else:
                            kind = f"off_link_ipv{address.version}"
                        attempts[phase][kind] += 1
                        if (kind == "delegated_dns" or kind.startswith("off_link")) and len(diagnostics[phase]) < 8:
                            caller = line.split("[", 1)[0].strip().rsplit("-", 1)[0]
                            diagnostics[phase].add(f"{kind} {caller} {address} port={port}")
                continue

            packet, sender = stream.recvfrom(48)
            name = sender[0]
            if name in {"lo", "docker0"}:
                continue
            if name not in bridges:
                try:
                    name = Path(os.readlink(interfaces / name / "master")).name
                except FileNotFoundError:
                    continue
            if name not in bridges:
                continue
            if sender[1] == 0x0800 and len(packet) >= 20:
                destination = ipaddress.ip_address(packet[16:20])
            elif sender[1] == 0x86DD and len(packet) >= 40:
                destination = ipaddress.ip_address(packet[24:40])
            else:
                continue
            packets[f"ipv{destination.version}"] += 1
            if not local_to(destination, bridges[name]):
                packets["off_bridge"] += 1

    _, drops = struct.unpack("=II", stream.getsockopt(263, 6, 8))
    trace_stats = "\n".join(path.read_text() for path in trace_instance.glob("per_cpu/cpu*/stats"))
    overruns = sum(map(int, re.findall(r"^(?:overrun|commit overrun|dropped events):\s*(\d+)",
                                      trace_stats, re.MULTILINE)))
    pending = sum(map(int, re.findall(r"^entries:\s*(\d+)", trace_stats, re.MULTILINE)))
    print("Bridge packets", json.dumps(packets, sort_keys=True), "drops", drops, flush=True)
    print("Guest destination attempts by phase", json.dumps(attempts, sort_keys=True),
          "trace overruns", overruns, "pending", pending, flush=True)
    print("Bounded DNS and off-link diagnostics",
          json.dumps({label: sorted(values) for label, values in diagnostics.items()}, sort_keys=True), flush=True)
    control = attempts["observer-controls"]
    controls_seen = all(control[name] for name in (
        "internal_ipv4", "internal_ipv6", "off_link_ipv4", "off_link_ipv6", "delegated_dns"
    ))
    unexpected = any((counts["off_link_ipv4"] or counts["off_link_ipv6"])
                     for label, counts in attempts.items() if label not in CONTROL_PHASES)
    dns_paths = [ready.parent / f"dns-{service}.json" for service in ("server", "worker")]
    dns_complete = all(path.is_file() for path in dns_paths)
    scoped_queries = [json.loads(path.read_text()) for path in dns_paths] if dns_complete else []
    unidentified_dns = any(attempts[label]["delegated_dns"]
                           and not any(report.get(label) for report in scoped_queries)
                           for label in JOB_PHASES)
    if not (controls_seen and JOB_PHASES <= attempts.keys() and packets["ipv4"] and packets["ipv6"]
            and dns_complete and not unidentified_dns
            and not (packets["off_bridge"] or drops or overruns or pending or unexpected or buffered)):
        raise SystemExit("STOP: capture controls, completeness or offline job destination check failed")


if __name__ == "__main__":
    main()
