"""预审报告与补正通知书（Jinja 模板，不调用 LLM）。"""

from __future__ import annotations

from typing import Any

from ..storage.files import save_report

_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>预审报告 - {app_no}</title>
<style>
body{{font-family:"Microsoft YaHei",sans-serif;max-width:960px;margin:32px auto;color:#222}}
h1{{font-size:22px}} h2{{font-size:16px;margin-top:28px}}
table{{border-collapse:collapse;width:100%;margin-top:8px}}
th,td{{border:1px solid #ddd;padding:8px;text-align:left;vertical-align:top}}
th{{background:#f5f5f5}} .blocker{{color:#b00020;font-weight:700}}
.major{{color:#b26a00}} .minor{{color:#555}}
.meta{{color:#666;font-size:13px}} .verdict{{font-size:18px;font-weight:700;margin:16px 0}}
</style></head><body>
<h1>人才补贴申报材料预审报告</h1>
<div class="meta">申报单号：{app_no} ｜ 申报人：{applicant} ｜ 版本：v{version}</div>
<div class="verdict">预审结论：{verdict_label}</div>
<p>本报告为辅助预审结果，不替代人工审批。冲突类疑点不会自动裁决。</p>
<h2>疑点汇总（{doubt_count} 条）</h2>
<table><tr><th>严重等级</th><th>层级</th><th>疑点</th><th>规则依据</th><th>建议</th></tr>
{rows}
</table>
<h2>补正要求</h2>
<p>{correction}</p>
</body></html>"""

_LABELS = {
    "blocker": "阻断",
    "major": "严重",
    "minor": "一般",
    "info": "提示",
}
_VERDICTS = {
    "needs_correction": "需补正",
    "manual_review": "待人工复核",
    "pass": "通过预审",
    "rejected": "驳回",
}


def render_report(state: dict[str, Any], doubts: list[dict[str, Any]], verdict: str) -> str:
    rows = []
    for doubt in doubts:
        rows.append(
            "<tr>"
            f"<td class='{doubt.get('severity', 'minor')}'>{_LABELS.get(doubt.get('severity', ''), doubt.get('severity', ''))}</td>"
            f"<td>{doubt.get('layer', '')}</td>"
            f"<td>{doubt.get('title', '')}<br><span class='meta'>{doubt.get('description', '')}</span></td>"
            f"<td>{doubt.get('rule_id', '')}</td>"
            f"<td>{doubt.get('suggestion', '')}</td>"
            "</tr>"
        )
    correction = (
        "请按上述疑点逐项补正后重新提交；补正后系统仅重跑受影响材料与比对。"
        if verdict == "needs_correction"
        else "无需补正。" if verdict == "pass" else "请审核员完成剩余人工复核。"
    )
    html = _TEMPLATE.format(
        app_no=state.get("application_id", ""),
        applicant=state.get("applicant_name", ""),
        version=state.get("version", 1),
        verdict_label=_VERDICTS.get(verdict, verdict),
        doubt_count=len(doubts),
        rows="\n".join(rows) or "<tr><td colspan='5'>无</td></tr>",
        correction=correction,
    )
    try:
        save_report(state["application_id"], int(state.get("version", 1)), html)
    except Exception:  # noqa: BLE001 - 报告落盘失败不阻断结论
        pass
    return html
