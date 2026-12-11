#!/usr/bin/env python3
"""Project entrypoint: run the Discord bot with ``python app.py``."""

from __future__ import annotations

import asyncio

from bot.__main__ import main


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
