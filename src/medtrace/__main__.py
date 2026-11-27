"""Run with ``python -m medtrace``."""

import uvicorn


def main() -> None:
    uvicorn.run("medtrace.main:create_app", factory=True, host="0.0.0.0", port=8000)  # noqa: S104 - container use


if __name__ == "__main__":
    main()
