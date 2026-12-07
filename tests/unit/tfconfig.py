"""The Terraform configuration as data, for the contract tests (D47): python-hcl2 parses each module's .tf files;
string literals lose their surrounding quotes, interpolations stay as `${...}` text. Nothing is evaluated."""

from pathlib import Path

import hcl2

ROOT = Path(__file__).resolve().parents[2]
INFRA = ROOT / "infra"


def _clean(value):
    if isinstance(value, dict):
        return {_unquote(k): _clean(v) for k, v in value.items() if k not in ("__is_block__", "__comments__")}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    return _unquote(value) if isinstance(value, str) else value


def _unquote(text: str) -> str:
    return text[1:-1] if len(text) >= 2 and text[0] == text[-1] == '"' else text


def load(directory: str) -> dict:
    """{"resource": {type: {name: attrs}}, "locals": {...}, "variable": {...}, "module": {...}} for one directory."""
    merged: dict = {"resource": {}, "locals": {}, "variable": {}, "module": {}, "output": {}}
    for path in sorted((INFRA / directory).glob("*.tf")):
        data = _clean(hcl2.loads(path.read_text(encoding="utf-8")))
        for block in data.get("resource", []):
            for type_, named in block.items():
                merged["resource"].setdefault(type_, {}).update(named)
        for block in data.get("locals", []):
            merged["locals"].update(block)
        for kind in ("variable", "module", "output"):
            for block in data.get(kind, []):
                merged[kind].update(block)
    return merged


def resource(directory: str, type_: str, name: str) -> dict:
    return load(directory)["resource"][type_][name]


def by_name(blocks: list[dict], name: str) -> dict:
    [found] = [b for b in blocks if b.get("name") == name]
    return found
