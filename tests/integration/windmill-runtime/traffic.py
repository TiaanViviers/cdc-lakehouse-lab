"""Count IP packets addressed off the bound internal bridges. Keep no packet data."""

import ipaddress
import json
import selectors
import signal
import socket
import sys


def main():
    ready, *bridges = sys.argv[1:]
    selector = selectors.DefaultSelector()
    for line in sys.stdin:
        interface, *subnets = line.split()
        if interface not in bridges:
            raise SystemExit("unexpected capture interface")
        stream = socket.socket(socket.AF_PACKET, socket.SOCK_DGRAM, socket.htons(3))
        stream.bind((interface, 0))
        selector.register(stream, selectors.EVENT_READ, [ipaddress.ip_network(subnet) for subnet in subnets])
    if len(selector.get_map()) != len(bridges):
        raise SystemExit("missing capture interface")
    count = {"ipv4": 0, "ipv6": 0, "off_bridge": 0}

    def finish(*_):
        print("Job window bridge packets", json.dumps(count), flush=True)
        raise SystemExit(count["off_bridge"] != 0 or not (count["ipv4"] + count["ipv6"]))

    signal.signal(signal.SIGTERM, finish)
    with open(ready, "x") as output:
        output.write("ready\n")
    while True:
        for key, _ in selector.select():
            packet, address = key.fileobj.recvfrom(128)
            protocol = address[1]
            if protocol == 0x0800 and len(packet) >= 20:
                ip = ipaddress.ip_address(packet[16:20])
                count["ipv4"] += 1
            elif protocol == 0x86DD and len(packet) >= 40:
                ip = ipaddress.ip_address(packet[24:40])
                count["ipv6"] += 1
            else:
                continue
            if not (any(ip in subnet for subnet in key.data) or
                    ip.version == 6 and (ip.is_link_local or ip in ipaddress.ip_network("ff02::/16"))):
                count["off_bridge"] += 1


if __name__ == "__main__":
    main()
