"""Print available retailer keys for a postal code.

Usage:
    python -m tools.lookup_retailers 12508
    python -m tools.lookup_retailers 12508 US
"""
from __future__ import annotations

import sys

from services.instacart import lookup_retailers


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: python -m tools.lookup_retailers POSTAL_CODE [COUNTRY_CODE]", file=sys.stderr)
        return 2
    postal_code = sys.argv[1]
    country_code = sys.argv[2] if len(sys.argv) > 2 else "US"
    retailers = lookup_retailers(postal_code, country_code)
    if not retailers:
        print("No retailers found.")
        return 0
    print(f"{'NAME':40s}  RETAILER_KEY")
    print("-" * 80)
    for r in retailers:
        key = r.get("retailer_key") or r.get("key") or r.get("id") or ""
        name = r.get("name") or r.get("retailer_name") or "(unnamed)"
        print(f"{name[:40]:40s}  {key}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
