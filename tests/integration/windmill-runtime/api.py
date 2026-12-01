"""Use an authenticated loopback HTTP request in the Windmill server namespace."""

import sys
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener


def request_bytes(token, method, endpoint, body=None):
    if not endpoint.startswith("/") or endpoint.startswith("//"):
        raise SystemExit("invalid local API endpoint")
    request = Request(
        f"http://127.0.0.1:8000/api{endpoint}",
        data=body,
        method=method,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
    )
    try:
        with build_opener(ProxyHandler({})).open(request, timeout=4) as response:
            result = response.read(262145)
            if len(result) > 262144:
                raise SystemExit("API response exceeded 256 KiB")
            return result
    except HTTPError as error:
        # Error bodies can echo job inputs or credentials.
        raise HTTPError(endpoint, error.code, "", {}, None) from None


def main():
    token_path, method, endpoint, *body = sys.argv[1:]
    try:
        response = request_bytes(
            Path(token_path).read_text().strip(), method, endpoint, body[0].encode() if body else None
        )
    except HTTPError as error:
        raise SystemExit(f"{method} {endpoint}: HTTP {error.code}") from None
    sys.stdout.buffer.write(response)


if __name__ == "__main__":
    main()
