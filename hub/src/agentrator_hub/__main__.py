"""Run the hub: ``agentrator-hub`` or ``python -m agentrator_hub``."""

from __future__ import annotations

import argparse
import logging
import os

import uvicorn

from .app import Settings, create_app


def main() -> None:
    parser = argparse.ArgumentParser(prog="agentrator-hub")
    parser.add_argument("--host", default=os.environ.get("AGENTRATOR_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("AGENTRATOR_PORT", "8787")))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    uvicorn.run(create_app(Settings()), host=args.host, port=args.port)


if __name__ == "__main__":
    main()
