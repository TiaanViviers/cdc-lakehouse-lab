"""Filter private Windmill credentials from a bounded diagnostic."""

from pathlib import Path
import sys


state = Path(sys.argv[1])
diagnostic = sys.stdin.read(32769)
for name in ("state-admin", "api-admin", "server-url", "worker-url", "server-password", "worker-password"):
    secret = (state / name).read_text().strip()
    if secret:
        diagnostic = diagnostic.replace(secret, "<redacted>")
sys.stdout.write(diagnostic[:32768])
