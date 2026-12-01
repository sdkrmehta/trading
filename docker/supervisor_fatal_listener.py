from __future__ import annotations

import os
import signal
import sys


def _parse_kv(raw: str) -> dict[str, str]:
    parsed: dict[str, str] = {}
    for token in raw.strip().split():
        if ":" in token:
            key, val = token.split(":", 1)
            parsed[key] = val
    return parsed


def main() -> int:
    """Shut down supervisord if a critical web/api process reaches FATAL state."""
    critical_processes = {"api", "web"}
    while True:
        sys.stdout.write("READY\n")
        sys.stdout.flush()

        header_line = sys.stdin.readline()
        if not header_line:
            break
        headers = _parse_kv(header_line)
        length = int(headers.get("len", "0"))
        payload = sys.stdin.read(length) if length > 0 else ""
        data = _parse_kv(payload)

        if (
            headers.get("eventname") == "PROCESS_STATE_FATAL"
            and data.get("processname") in critical_processes
        ):
            sys.stderr.write(
                f"CRITICAL: Process '{data.get('processname')}' entered FATAL state; "
                "terminating container supervisor for clean restart.\n"
            )
            sys.stderr.flush()
            os.kill(os.getppid(), signal.SIGTERM)

        sys.stdout.write("RESULT 2\nOK")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
