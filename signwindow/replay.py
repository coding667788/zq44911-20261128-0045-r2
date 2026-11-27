"""replay CASE：为每个查询输出三值结论与可重走证据前缀。

输入：{"case": "replay", "log": [event...], "queries": [query...]}
输出：{"case": "replay", "log": ..., "results":
        [{"query": ..., "conclusion": ..., "prefix": [event-id...]}...]}

每个查询锚定在事件 at 上，只能观察 at 的祖先闭包，因此最终工单
（链上更晚的事件）无法倒证早期资格。输出的 prefix 是结论所依赖的
最小闭合证据集，可由独立校验器（checker）原样重走。
"""
from __future__ import annotations

from .model import (ModelError, ancestors, evaluate, index_events, topo_order,
                    validate_query)


def run_replay(case):
    if not isinstance(case, dict):
        raise ModelError("case must be a JSON object")
    log = case.get("log")
    queries = case.get("queries")
    if not isinstance(queries, list):
        raise ModelError("case.queries must be a list")
    by_id = index_events(log)
    topo_order(by_id)
    results = []
    for q in queries:
        validate_query(q)
        if q["at"] not in by_id:
            raise ModelError(
                f"query {q.get('id')!r} anchors at unknown event {q['at']!r}")
        observable = ancestors(by_id, [q["at"]])
        conclusion, evidence = evaluate(by_id, observable, q)
        results.append({
            "query": q,
            "conclusion": conclusion,
            "prefix": sorted(evidence),
        })
    return {"case": "replay", "log": log, "results": results}
