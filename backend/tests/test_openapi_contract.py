"""Contract-drift test: runtime FastAPI OpenAPI vs docs/API_SPECIFICATION.yaml (ADR 001)."""

from pathlib import Path
from typing import Any

import yaml

from app.main import create_app
from tests.conftest import make_settings

SPEC_PATH = Path(__file__).resolve().parents[2] / "docs" / "API_SPECIFICATION.yaml"
IGNORED_KEYS = {"title", "summary", "description"}


def _normalize(node: Any, *, property_map: bool = False) -> Any:
    """Drop prose keywords; keep keys of a ``properties`` map (a field may be named "title")."""
    if isinstance(node, dict):
        return {
            k: _normalize(v, property_map=(k == "properties" and not property_map))
            for k, v in sorted(node.items())
            if property_map or k not in IGNORED_KEYS
        }
    if isinstance(node, list):
        normalized = [_normalize(v) for v in node]
        if all(isinstance(v, str) for v in normalized):
            return sorted(normalized)  # enum/required/tags order is not semantic
        return normalized
    return node


def _inline_refs(node: Any, spec: dict[str, Any]) -> Any:
    """Inline shared responses/parameters (FastAPI emits them inline); keep schema $refs."""
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith(("#/components/responses/", "#/components/parameters/")):
            _, _, kind, name = ref.split("/")
            return _inline_refs(spec["components"][kind][name], spec)
        return {k: _inline_refs(v, spec) for k, v in node.items()}
    if isinstance(node, list):
        return [_inline_refs(v, spec) for v in node]
    return node


def _runtime(tmp_path: Path) -> dict[str, Any]:
    spec: dict[str, Any] = create_app(make_settings(tmp_path)).openapi()
    return spec


def _checked_in() -> dict[str, Any]:
    spec: dict[str, Any] = yaml.safe_load(SPEC_PATH.read_text(encoding="utf-8"))
    spec["paths"] = _inline_refs(spec["paths"], spec)
    return spec


def test_spec_is_openapi_31() -> None:
    assert _checked_in()["openapi"].startswith("3.1")


def test_paths_match(tmp_path: Path) -> None:
    runtime, spec = _runtime(tmp_path), _checked_in()
    assert sorted(runtime["paths"]) == sorted(spec["paths"]), "endpoint set drifted"
    for path, ops in runtime["paths"].items():
        assert _normalize(ops) == _normalize(spec["paths"][path]), f"operation drift at {path}"


def test_component_schemas_match(tmp_path: Path) -> None:
    runtime = _runtime(tmp_path)["components"]["schemas"]
    spec = _checked_in()["components"]["schemas"]
    assert sorted(runtime) == sorted(spec), "schema set drifted"
    for name in runtime:
        assert _normalize(runtime[name]) == _normalize(spec[name]), f"schema drift: {name}"
