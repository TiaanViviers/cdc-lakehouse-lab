"""Check the resource plan against a guest envelope using rendered Compose JSON."""

import argparse
from decimal import Decimal
import json
import sys


MIB = 1024 * 1024
GUEST_CPU_RESERVE = Decimal("0.50")
GUEST_MEMORY_RESERVE = 384 * MIB

LAKE = ("lake-catalog", "object-store")
CLIENT = ("lake-client",)
SERVER = LAKE + ("windmill-db", "windmill-server")
FLOW = SERVER + ("windmill-worker",)
STAGES = {
    "lake-bootstrap": LAKE + CLIENT,
    "state-migration": SERVER,
    "manual-or-scheduled-flow": FLOW,
    "flow-and-independent-reader": FLOW + CLIENT,
    "flow-with-both-client-slots": FLOW + CLIENT + CLIENT,
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--guest-cpus", type=int, default=2)
    parser.add_argument("--guest-mib", type=int, default=2048)
    args = parser.parse_args()
    services = json.load(sys.stdin, parse_float=Decimal)["services"]
    high_cpu = Decimal(0)
    high_memory = 0
    for stage, names in STAGES.items():
        cpu = sum(Decimal(services[name]["cpus"]) for name in names)
        memory = sum(int(services[name]["mem_limit"]) for name in names)
        print(f"{stage}: {cpu:.2f} CPU, {memory / MIB:g} MiB")
        high_cpu = max(high_cpu, cpu)
        high_memory = max(high_memory, memory)

    cpu_needed = high_cpu + GUEST_CPU_RESERVE
    memory_needed = high_memory + GUEST_MEMORY_RESERVE
    print(f"Peak plus guest reserve: {cpu_needed:.2f} CPU, {memory_needed / MIB:g} MiB")
    if cpu_needed > args.guest_cpus or memory_needed > args.guest_mib * MIB:
        print(f"STOP: exceeds {args.guest_cpus} CPU / {args.guest_mib} MiB guest")
        return 1
    print(f"Arithmetic fits {args.guest_cpus} CPU / {args.guest_mib} MiB guest")
    return 0


if __name__ == "__main__":
    sys.exit(main())
