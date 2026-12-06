"""Every translated error names a key in en.json, with the placeholders its message uses."""

import ast
import json
import string
from pathlib import Path

ROOT = Path(__file__).parent.parent / "custom_components" / "sextant"


def _raises():
    for path in ROOT.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, "id", None) == "HomeAssistantError":
                kw = {k.arg: k.value for k in node.keywords}
                if "translation_key" in kw:
                    yield path.name, node, kw


def test_translated_errors_match_en_json():
    messages = json.loads((ROOT / "translations" / "en.json").read_text())["exceptions"]
    seen = 0
    for name, node, kw in _raises():
        seen += 1
        where = f"{name}:{node.lineno}"
        key = kw["translation_key"].value
        assert key in messages, where
        # Without the domain the frontend cannot look the key up.
        assert getattr(kw.get("translation_domain"), "id", None) == "DOMAIN", where
        # A positional English message keeps str(err) readable when the translation cache is stale (reload_code).
        assert node.args, f"{where}: no positional fallback message"
        first = node.args[0]
        assert not (isinstance(first, ast.Constant) and not str(first.value).strip()), f"{where}: empty fallback"
        wanted = {f for _, f, _, _ in string.Formatter().parse(messages[key]["message"]) if f}
        given = set()
        if "translation_placeholders" in kw:
            given = {k.value for k in kw["translation_placeholders"].keys}
        assert given == wanted, where
    assert seen >= 19
