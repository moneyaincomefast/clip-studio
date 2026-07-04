"""Verify the installation: every local dependency the pipeline needs.

Usage: python -m app.cli.doctor
Exits non-zero if any component is unhealthy. Shares its checks with
/api/health (see app.services.health).
"""

from __future__ import annotations

import asyncio

from app.core.db import dispose_engine
from app.services.health import check_all

GREEN = "\033[32m"
RED = "\033[31m"
RESET = "\033[0m"


async def _run() -> int:
    components = await check_all()
    await dispose_engine()

    healthy = True
    for name, result in sorted(components.items()):
        if result.status == "ok":
            print(f"  {GREEN}✓{RESET} {name}")
        else:
            healthy = False
            print(f"  {RED}✗{RESET} {name}: {result.detail}")

    if not healthy:
        print(f"\n{RED}Some components are unhealthy.{RESET}")
        return 1
    print(f"\n{GREEN}All components healthy.{RESET}")
    return 0


def main() -> int:
    return asyncio.run(_run())


if __name__ == "__main__":
    raise SystemExit(main())
