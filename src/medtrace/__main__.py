"""Run locally with ``python -m medtrace``. Works the same on Windows, macOS and Linux.

``python -m medtrace --lan`` also serves phones on the same Wi-Fi: it prints the laptop's
network address and puts it inside every QR, so a phone camera opens the stickers.
"""

import argparse
import os
import socket

import uvicorn

PORT = 8000


def lan_ip() -> str:
    """The laptop's address on the local network (no traffic is actually sent)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 80))  # documentation address, never routed
            return str(s.getsockname()[0])
        except OSError:
            return "127.0.0.1"


def main() -> None:
    parser = argparse.ArgumentParser(prog="python -m medtrace")
    parser.add_argument("--lan", action="store_true", help="let phones on this Wi-Fi connect")
    parser.add_argument("--port", type=int, default=PORT)
    args = parser.parse_args()

    host = "127.0.0.1"
    url = f"http://localhost:{args.port}"
    if args.lan:
        host = "0.0.0.0"  # noqa: S104 - deliberately reachable from the local network
        url = f"http://{lan_ip()}:{args.port}"
        os.environ.setdefault("MEDTRACE_PUBLIC_BASE_URL", url)
    print(f"\n  MedTrace is starting at {url}")
    print("  Staff PIN: the value of MEDTRACE_STAFF_PIN (1234 if not set)\n")
    uvicorn.run("medtrace.main:create_app", factory=True, host=host, port=args.port)


if __name__ == "__main__":
    main()
