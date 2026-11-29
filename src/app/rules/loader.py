"""规则包加载与版本哈希。规则是数据，求值器是代码。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import yaml

from ..core.ids import canonical_json

PACK_DIR = Path(__file__).parent / "packs"


def _bundle_hash(rules: list[dict[str, Any]]) -> str:
    return hashlib.sha256(canonical_json(rules).encode("utf-8")).hexdigest()


def load_rule_pack(pack_dir: Path | None = None) -> dict[str, Any]:
    directory = pack_dir or PACK_DIR
    rules: list[dict[str, Any]] = []
    versions: set[str] = set()
    for path in sorted(directory.glob("*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        version = str(data.get("version", "0"))
        versions.add(version)
        layer = data.get("layer")
        for rule in data.get("rules", []):
            item = dict(rule)
            item.setdefault("layer", layer)
            item.setdefault("_file", path.name)
            rules.append(item)
    rules.sort(key=lambda item: item.get("id", ""))
    version = "+".join(sorted(versions)) or "0"
    return {
        "version": version,
        "hash": _bundle_hash(rules),
        "rules": rules,
    }


def rules_for_layer(pack: dict[str, Any], layer: str) -> list[dict[str, Any]]:
    return [rule for rule in pack.get("rules", []) if rule.get("layer") == layer]


def all_rules(pack: dict[str, Any]) -> list[dict[str, Any]]:
    return list(pack.get("rules", []))
