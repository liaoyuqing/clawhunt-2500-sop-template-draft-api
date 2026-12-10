from __future__ import annotations

import json
from pathlib import Path

from app.main import create_app

ROOT = Path(__file__).resolve().parents[1]

EXPECTED_PATHS = {
    "/api/sop/templates": {"get", "post"},
    "/api/sop/templates/{template_id}": {"get", "patch", "delete"},
    "/api/sop/templates/{template_id}/steps": {"post"},
    "/api/sop/templates/{template_id}/steps/{seq}": {"post", "patch", "delete"},
    "/api/sop/templates/{template_id}/steps/order": {"put"},
    "/api/sop/templates/{template_id}/draft": {"post"},
    "/healthz": {"get"},
}


def _document() -> dict:
    return create_app(seed=False).openapi()


def test_openapi_lists_every_documented_operation():
    document = _document()
    paths = document["paths"]
    sop_paths = {path for path in paths if path.startswith("/api/sop")}
    assert len(sop_paths) == 6
    operations = sum(
        len([method for method in paths[path] if method in {"get", "post", "patch", "put", "delete"}])
        for path in sop_paths
    )
    assert operations == 11


def test_openapi_paths_and_methods_are_stable():
    document = _document()
    for path, methods in EXPECTED_PATHS.items():
        assert path in document["paths"], path
        present = set(document["paths"][path])
        assert set(methods) <= present, (path, present)


def test_every_sop_operation_documents_the_error_contract():
    document = _document()
    for path, entry in document["paths"].items():
        if not path.startswith("/api/sop"):
            continue
        for method, operation in entry.items():
            if method not in {"get", "post", "patch", "put", "delete"}:
                continue
            codes = set(operation["responses"])
            for code in ("401", "403", "404", "409", "422"):
                assert code in codes, (path, method, code)


def test_success_status_codes_match_the_implementation():
    document = _document()
    assert "201" in document["paths"]["/api/sop/templates"]["post"]["responses"]
    assert "201" in document["paths"]["/api/sop/templates/{template_id}/steps"]["post"]["responses"]
    assert "201" in document["paths"]["/api/sop/templates/{template_id}/draft"]["post"]["responses"]
    assert "204" in document["paths"]["/api/sop/templates/{template_id}"]["delete"]["responses"]
    assert (
        "204"
        in document["paths"]["/api/sop/templates/{template_id}/steps/{seq}"]["delete"]["responses"]
    )


def test_component_schemas_cover_requests_and_responses():
    schemas = _document()["components"]["schemas"]
    required = {
        "TemplateCreate",
        "TemplatePatch",
        "TemplateOut",
        "TemplateDetail",
        "TemplatePage",
        "StepIn",
        "StepPatch",
        "StepOut",
        "ReorderRequest",
    }
    assert required <= set(schemas)


def test_due_rule_and_condition_are_discriminated_unions():
    schemas = _document()["components"]["schemas"]
    step_in = schemas["StepIn"]["properties"]
    assert step_in["due_rule"]["discriminator"]["propertyName"] == "type"
    assert step_in["condition"]["discriminator"]["propertyName"] == "kind"
    mapping = step_in["due_rule"]["discriminator"]["mapping"]
    assert set(mapping) == {"relative", "absolute", "after_step"}
    condition_mapping = step_in["condition"]["discriminator"]["mapping"]
    assert set(condition_mapping) == {"always", "field_equals", "field_in", "all", "any", "not"}


def test_response_schema_carries_the_audit_columns():
    schemas = _document()["components"]["schemas"]
    props = schemas["TemplateOut"]["properties"]
    for field in ("id", "org_id", "site_id", "created_at", "updated_at"):
        assert field in props
    assert props["id"]["type"] == "string"
    assert props["id"]["format"] == "uuid"


def test_operations_are_tagged_for_the_api_reference():
    document = _document()
    for path, entry in document["paths"].items():
        if not path.startswith("/api/sop"):
            continue
        for method, operation in entry.items():
            if method in {"get", "post", "patch", "put", "delete"}:
                assert operation["tags"] == ["sop-templates"]


def test_checked_in_openapi_json_matches_the_generated_document():
    target = ROOT / "docs" / "openapi.json"
    assert target.exists(), "run python scripts/export_openapi.py first"
    stored = json.loads(target.read_text(encoding="utf-8"))
    generated = json.loads(json.dumps(_document()))
    assert stored["openapi"] == generated["openapi"]
    assert set(stored["paths"]) == set(generated["paths"])
    assert stored["components"]["schemas"] == generated["components"]["schemas"]

