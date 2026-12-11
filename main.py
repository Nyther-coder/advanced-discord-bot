#!/usr/bin/env python3
"""Compatibility entrypoint for hosts that start ``main.py``."""

from __future__ import annotations

import asyncio

from bot.__main__ import main


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
