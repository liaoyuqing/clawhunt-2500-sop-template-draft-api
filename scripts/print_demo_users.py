'''Print the fictional identity keys used by the X-Stub-User header.'''
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.seed import DEMO_USERS, demo_user_id  # noqa: E402


def main() -> int:
    print(f"{'key':<26}{'role':<18}{'org':<16}{'site':<18}id")
    for key, org_id, site_id, _name in DEMO_USERS:
        role = key.split("@", 1)[0]
        print(f"{key:<26}{role:<18}{org_id:<16}{site_id:<18}{demo_user_id(key)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
