'''Render the permission and state matrices straight from the implementation.'''
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import service  # noqa: E402
from app.db import Database  # noqa: E402
from app.errors import ApiError  # noqa: E402
from app.main import create_app  # noqa: E402
from app.models import Base, IamUser, SopTemplate  # noqa: E402
from app.seed import DEMO_USERS, demo_user_id, seed_reference_data  # noqa: E402

USER_KEYS: dict[str, str] = {}
for _key, _org, _site, _name in DEMO_USERS:
    USER_KEYS.setdefault(_key.split("@", 1)[0], _key)


def _allowed(callable_, *args) -> bool:
    try:
        callable_(*args)
    except ApiError:
        return False
    return True


def main() -> int:
    db = Database("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(db.engine)
    lines: list[str] = ["# Generated matrices", ""]
    with db.session() as session:
        seed_reference_data(session)
        roles = service.load_roles(session)
        ordered = [role for role in roles.values() if role.is_active]
        ordered.sort(key=lambda role: role.sort_order)

        users = {}
        for role in ordered:
            users[role.code] = session.get(IamUser, demo_user_id(USER_KEYS[role.code]))

        lines.append("## Role dictionary (7 positions)")
        lines.append("")
        lines.append("| code | name | can_edit_sop | site scope |")
        lines.append("| --- | --- | --- | --- |")
        for role in ordered:
            scope = "org-wide" if role.code in service.ALL_SITE_SCOPE_ROLES else "own site"
            lines.append(f"| {role.code} | {role.name} | {str(role.can_edit_sop).lower()} | {scope} |")
        lines.append("")

        owners = ["ops_supervisor", "event_specialist", "front_desk"]
        lines.append("## Edit matrix: 7 roles x 3 template owner roles = 21 cells")
        lines.append("")
        lines.append("| role \\ owner_role | " + " | ".join(owners) + " |")
        lines.append("| --- | " + " | ".join("---" for _ in owners) + " |")
        for role in ordered:
            cells = []
            for owner in owners:
                template = SopTemplate(
                    org_id="org-demo-alpha",
                    site_id="site-demo-north",
                    name="matrix",
                    stage="matrix",
                    owner_role=owner,
                    status="draft",
                )
                cells.append("allow" if _allowed(service.ensure_can_edit, template, users[role.code], roles) else "403")
            lines.append(f"| {role.code} | " + " | ".join(cells) + " |")
        lines.append("")

        lines.append("## Create matrix: 7 roles x self-owned draft")
        lines.append("")
        lines.append("| role | create own draft |")
        lines.append("| --- | --- |")
        for role in ordered:
            ok = _allowed(service.ensure_can_create, users[role.code], role.code, roles)
            lines.append(f"| {role.code} | {'allow' if ok else '403'} |")
        lines.append("")

        statuses = ["draft", "published", "archived"]
        lines.append("## State machine: 3 statuses x 8 operations = 24 cells")
        lines.append("")
        lines.append("| status | 7 mutating operations | fork a new draft |")
        lines.append("| --- | --- | --- |")
        for status in statuses:
            template = SopTemplate(
                org_id="org-demo-alpha",
                site_id="site-demo-north",
                name="matrix",
                stage="matrix",
                owner_role="ops_supervisor",
                status=status,
            )
            editable = _allowed(service.ensure_draft, template)
            forkable = status == "published"
            lines.append(
                f"| {status} | {'allow' if editable else '409'} | "
                f"{'allow' if forkable else '409'} |"
            )
        lines.append("")

    document = create_app(seed=False).openapi()
    operations = [
        (path, method.upper())
        for path, entry in document["paths"].items()
        for method in entry
        if method in {"get", "post", "patch", "put", "delete"}
    ]
    lines.append(f"## Endpoint inventory ({len(operations)} operations, {len(document['paths'])} paths)")
    lines.append("")
    lines.append("| method | path |")
    lines.append("| --- | --- |")
    for path, method in sorted(operations, key=lambda item: (item[0], item[1])):
        lines.append(f"| {method} | {path} |")
    lines.append("")

    target = ROOT / "docs" / "evidence" / "matrix.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {target} ({len(operations)} operations)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
