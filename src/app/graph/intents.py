"""意图识别：STATUS 关键词先行，其余由 DeepSeek 区分 REVIEW / ASK。"""

from __future__ import annotations

import re
from enum import Enum

from ..llm.adapters import DeepSeekClient
from ..llm.prompts import INTENT_SYSTEM, INTENT_USER, PROMPT_VERSION

STATUS_WORDS = ("状态", "进度", "到哪一步", "完成了吗", "结果出来了吗")
REVIEW_WORDS = ("预审", "审核", "复核", "帮我看看", "重新审", "重新检查", "提交材料")
ASK_WORDS = ("为什么", "解释", "原因", "疑点", "什么问题", "怎么改")


class Intent(str, Enum):
    REVIEW = "REVIEW"
    ASK = "ASK"
    STATUS = "STATUS"


def keyword_intent(query: str) -> Intent | None:
    text = re.sub(r"\s+", "", query or "")
    if any(word in text for word in STATUS_WORDS):
        return Intent.STATUS
    if any(word in text for word in REVIEW_WORDS):
        return Intent.REVIEW
    if any(word in text for word in ASK_WORDS):
        return Intent.ASK
    return None


async def classify_intent(
    query: str,
    *,
    status: str,
    verdict: str,
    llm: DeepSeekClient,
    rule_version: str = "none",
) -> dict:
    keyword = keyword_intent(query)
    if keyword == Intent.STATUS:
        return {"intent": Intent.STATUS.value, "confidence": 1.0, "rationale": "关键词命中 STATUS"}
    try:
        result = await llm.complete_json(
            INTENT_SYSTEM,
            INTENT_USER.format(status=status, verdict=verdict or "无", query=query),
            prompt_version=PROMPT_VERSION,
            rule_version=rule_version,
            node="classify_intent",
            max_tokens=300,
            timeout=12,
        )
        intent = str(result.data.get("intent", "")).upper()
        confidence = float(result.data.get("confidence", 0.0) or 0.0)
        if intent in {item.value for item in Intent} and confidence >= 0.6:
            return {
                "intent": intent,
                "confidence": confidence,
                "rationale": str(result.data.get("rationale", "")),
            }
    except Exception:  # noqa: BLE001
        pass
    if keyword:
        return {"intent": keyword.value, "confidence": 0.7, "rationale": "关键词兜底"}
    return {"intent": Intent.ASK.value, "confidence": 0.4, "rationale": "无法判断，转为咨询"}
