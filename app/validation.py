from __future__ import annotations

import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from app.errors import invalid
from app.models import RoleDictionary

MAX_STEPS = 200
MAX_CONDITION_DEPTH = 5


@dataclass
class StepDraft:
    """Detached step snapshot used for validation before/without persistence."""

    id: uuid.UUID
    seq: int
    name: str
    exec_role: str
    due_rule: dict[str, Any]
    condition: dict[str, Any]
    depends_on: list[uuid.UUID] = field(default_factory=list)
    is_required: bool = True


@dataclass
class TemplateDraft:
    name: str
    stage: str
    owner_role: str
    steps: list[StepDraft] = field(default_factory=list)


def condition_depth(condition: Any) -> int:
    """Depth of the nested condition tree (leaf = 1)."""
    if not isinstance(condition, dict):
        return 0
    kind = condition.get("kind")
    if kind in {"all", "any"}:
        children = condition.get("conditions") or []
        if not children:
            return 1
        return 1 + max(condition_depth(child) for child in children)
    if kind == "not":
        return 1 + condition_depth(condition.get("condition"))
    return 1


def find_cycle(edges: Mapping[uuid.UUID, Sequence[uuid.UUID]]) -> list[uuid.UUID] | None:
    """Return the node path of one cycle (first node repeated at the end), or None."""
    WHITE, GRAY, BLACK = 0, 1, 2
    color: dict[uuid.UUID, int] = {node: WHITE for node in edges}
    stack: list[uuid.UUID] = []

    def visit(node: uuid.UUID) -> list[uuid.UUID] | None:
        color[node] = GRAY
        stack.append(node)
        for neighbour in edges.get(node, ()):
            if neighbour not in color:
                continue
            state = color[neighbour]
            if state == GRAY:
                start = stack.index(neighbour)
                return stack[start:] + [neighbour]
            if state == WHITE:
                found = visit(neighbour)
                if found is not None:
                    return found
        stack.pop()
        color[node] = BLACK
        return None

    for node in edges:
        if color[node] == WHITE:
            found = visit(node)
            if found is not None:
                return found
    return None


def validate_draft(draft: TemplateDraft, roles: Mapping[str, RoleDictionary]) -> list[dict[str, Any]]:
    """Return every violation found, in a fixed order (stage, seq, role, refs, cycle)."""
    errors: list[dict[str, Any]] = []

    if draft.name is None or str(draft.name).strip() == "":
        errors.append({"code": "TEMPLATE_NAME_EMPTY", "message": "template name must not be empty"})

    if draft.stage is None or str(draft.stage).strip() == "":
        errors.append({"code": "STAGE_NAME_EMPTY", "message": "stage name must not be empty"})

    owner = roles.get(draft.owner_role)
    if owner is None or not owner.is_active:
        errors.append(
            {
                "code": "OWNER_ROLE_UNKNOWN",
                "message": "owner_role is not an active position in the role dictionary",
                "owner_role": draft.owner_role,
            }
        )

    if len(draft.steps) > MAX_STEPS:
        errors.append(
            {
                "code": "TOO_MANY_STEPS",
                "message": "a template may not hold more than 200 steps",
                "actual": len(draft.steps),
                "max": MAX_STEPS,
            }
        )

    seqs = [step.seq for step in draft.steps]
    duplicates = sorted({seq for seq in seqs if seqs.count(seq) > 1})
    if duplicates:
        errors.append(
            {
                "code": "SEQ_DUPLICATE",
                "message": "step seq values must be unique inside one template",
                "duplicates": duplicates,
            }
        )
    expected = list(range(1, len(draft.steps) + 1))
    if not duplicates and seqs != expected:
        errors.append(
            {
                "code": "SEQ_NOT_CONTIGUOUS",
                "message": "step seq must run 1..N without gaps",
                "expected": expected,
                "actual": seqs,
                "missing": [seq for seq in expected if seq not in seqs],
            }
        )

    ids = [step.id for step in draft.steps]
    id_set = set(ids)
    if len(id_set) != len(ids):
        errors.append(
            {
                "code": "STEP_ID_DUPLICATE",
                "message": "step ids must be unique inside one template",
            }
        )

    edges: dict[uuid.UUID, list[uuid.UUID]] = {}
    for step in draft.steps:
        role = roles.get(step.exec_role)
        if role is None or not role.is_active:
            errors.append(
                {
                    "code": "EXEC_ROLE_UNKNOWN",
                    "message": "exec_role is not an active position in the role dictionary",
                    "seq": step.seq,
                    "exec_role": step.exec_role,
                }
            )

        due_rule = step.due_rule if isinstance(step.due_rule, dict) else {}
        if due_rule.get("type") == "after_step":
            raw = due_rule.get("step_id")
            try:
                ref = uuid.UUID(str(raw))
            except (TypeError, ValueError):
                ref = None
            if ref is None or ref not in id_set:
                errors.append(
                    {
                        "code": "DUE_RULE_STEP_UNKNOWN",
                        "message": "due_rule.after_step must reference a step of the same template",
                        "seq": step.seq,
                        "step_id": str(raw),
                    }
                )

        depth = condition_depth(step.condition)
        if depth > MAX_CONDITION_DEPTH:
            errors.append(
                {
                    "code": "CONDITION_TOO_DEEP",
                    "message": "condition nesting exceeds the supported depth",
                    "seq": step.seq,
                    "depth": depth,
                    "max_depth": MAX_CONDITION_DEPTH,
                }
            )

        for dependency in step.depends_on:
            if dependency == step.id:
                errors.append(
                    {
                        "code": "DEPENDS_ON_SELF",
                        "message": "a step may not depend on itself",
                        "seq": step.seq,
                    }
                )
            elif dependency not in id_set:
                errors.append(
                    {
                        "code": "DEPENDS_ON_UNKNOWN",
                        "message": "depends_on must point at an existing step of the same template",
                        "seq": step.seq,
                        "step_id": str(dependency),
                    }
                )
            else:
                edges.setdefault(step.id, []).append(dependency)
        edges.setdefault(step.id, [])

    cycle = find_cycle(edges)
    if cycle is not None:
        by_id = {step.id: step for step in draft.steps}
        cycle_steps = [
            {"id": str(node), "seq": by_id[node].seq, "name": by_id[node].name}
            for node in cycle[:-1]
        ]
        errors.append(
            {
                "code": "DEPENDS_ON_CYCLE",
                "message": "depends_on must be acyclic; the following steps form a cycle",
                "cycle": [entry["seq"] for entry in cycle_steps],
                "cycle_step_ids": [entry["id"] for entry in cycle_steps],
                "cycle_steps": cycle_steps,
            }
        )

    return errors


def raise_if_invalid(errors: list[dict[str, Any]]) -> None:
    if not errors:
        return
    extra: dict[str, Any] = {"errors": errors}
    cycle = next((item for item in errors if item["code"] == "DEPENDS_ON_CYCLE"), None)
    if cycle is not None:
        extra["cycle"] = cycle["cycle"]
        extra["cycle_step_ids"] = cycle["cycle_step_ids"]
        extra["cycle_steps"] = cycle["cycle_steps"]
    raise invalid(
        "TEMPLATE_VALIDATION_FAILED",
        "template validation failed",
        **extra,
    )

