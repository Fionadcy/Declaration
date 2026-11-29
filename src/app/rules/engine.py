"""规则引擎：按层执行确定性求值器，异常不中断整层。"""

from __future__ import annotations

from typing import Any

from .consistency import check_consistency
from .evaluators import REGISTRY, Finding, RuleContext
from .loader import rules_for_layer


class RuleEngine:
    def __init__(self, pack: dict[str, Any]):
        self.pack = pack

    @property
    def version(self) -> str:
        return str(self.pack.get("version", "0"))

    @property
    def pack_hash(self) -> str:
        return str(self.pack.get("hash", ""))

    def evaluate_layer(self, layer: str, ctx: RuleContext) -> list[Finding]:
        findings: list[Finding] = []
        for rule in rules_for_layer(self.pack, layer):
            evaluator = REGISTRY.get(rule.get("evaluator", ""))
            if evaluator is None:
                findings.append(
                    Finding(
                        rule_id=rule.get("id", "UNKNOWN"),
                        layer=layer,
                        category="rule_error",
                        title="规则求值器缺失",
                        description=f"规则 {rule.get('id')} 引用了未注册的求值器 {rule.get('evaluator')}。",
                        severity="info",
                        source="rule",
                        anchor_precision="document",
                    )
                )
                continue
            try:
                result = evaluator(ctx, rule)
            except Exception as exc:  # 单条规则失败不拖垮整层
                findings.append(
                    Finding(
                        rule_id=rule.get("id", "UNKNOWN"),
                        layer=layer,
                        category="rule_error",
                        title="规则执行失败",
                        description=f"{rule.get('id')} 执行异常：{exc}",
                        severity="info",
                        source="rule",
                        anchor_precision="document",
                    )
                )
                continue
            for finding in result or []:
                findings.append(finding)
        return findings

    def evaluate_layers(self, layers: list[str], ctx: RuleContext) -> list[Finding]:
        findings: list[Finding] = []
        for layer in layers:
            findings.extend(self.evaluate_layer(layer, ctx))
        return findings

    def evaluate_consistency(self, ctx: RuleContext) -> list[Finding]:
        return check_consistency(ctx)
