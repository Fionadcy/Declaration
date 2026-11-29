"""LangGraph 审核骨架。图是唯一的控制流所有者。"""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from . import nodes
from .state import AuditState


def build_graph(checkpointer=None):
    builder = StateGraph(AuditState)
    builder.add_node("intake", nodes.intake_node)
    builder.add_node("classify_intent", nodes.classify_intent_node)
    builder.add_node("supervisor_plan", nodes.supervisor_plan_node)
    builder.add_node("l1_completeness", nodes.l1_completeness_node)
    builder.add_node("parse_document", nodes.parse_document_node)
    builder.add_node("join_parse", nodes.join_parse_node)
    builder.add_node("l2_quality", nodes.l2_quality_node)
    builder.add_node("l3_format", nodes.l3_format_node)
    builder.add_node("l4_eligibility", nodes.l4_eligibility_node)
    builder.add_node("consistency_check", nodes.consistency_node)
    builder.add_node("join_checks", nodes.join_checks_node)
    builder.add_node("aggregate_doubts", nodes.aggregate_doubts_node)
    builder.add_node("explain_doubts", nodes.explain_doubts_node)
    builder.add_node("human_review", nodes.human_review_node)
    builder.add_node("finalize", nodes.finalize_node)
    builder.add_node("answer_query", nodes.answer_query_node)

    builder.add_edge(START, "intake")
    builder.add_edge("intake", "classify_intent")
    builder.add_conditional_edges(
        "classify_intent",
        nodes.route_after_intent,
        {"supervisor_plan": "supervisor_plan", "answer_query": "answer_query"},
    )
    builder.add_edge("supervisor_plan", "l1_completeness")
    builder.add_conditional_edges(
        "l1_completeness",
        nodes.route_after_l1,
        ["parse_document", "join_parse", "aggregate_doubts", "answer_query"],
    )
    builder.add_edge("parse_document", "join_parse")
    builder.add_edge("join_parse", "l2_quality")
    builder.add_conditional_edges(
        "l2_quality",
        nodes.route_after_l2,
        ["l3_format", "l4_eligibility", "consistency_check", "aggregate_doubts"],
    )
    builder.add_edge(["l3_format", "l4_eligibility", "consistency_check"], "join_checks")
    builder.add_edge("join_checks", "aggregate_doubts")
    builder.add_edge("aggregate_doubts", "explain_doubts")
    builder.add_conditional_edges(
        "explain_doubts",
        nodes.route_after_aggregate,
        {"human_review": "human_review", "finalize": "finalize"},
    )
    builder.add_edge("human_review", "finalize")
    builder.add_edge("finalize", END)
    builder.add_edge("answer_query", END)
    return builder.compile(checkpointer=checkpointer or InMemorySaver())


_graph = None


def get_graph():
    global _graph
    if _graph is None:
        _graph = build_graph()
    return _graph
