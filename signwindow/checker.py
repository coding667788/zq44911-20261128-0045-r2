"""独立校验器：仅凭日志、查询、结论与前缀重走结论。

输入（即 replay 的输出文档）：
  {"case": ..., "log": [event...],
   "results": [{"query": ..., "conclusion": ..., "prefix": [...]}...]}
输出：{"case": "check", "ok": bool,
        "results": [{"query_id": ..., "ok": bool, "problems": [...]}...]}

校验器拒绝：
  * 前缀含查询锚点 at 不可观察的事件（用最终工单倒证早期资格）；
  * 前缀对 parents 不闭合（证据链断裂）；
  * 重走结论与声称结论不一致。
"""
from __future__ import annotations

from .model import (CONCLUSIONS, ModelError, ancestors, evaluate,
                    index_events, topo_order, validate_query)


def check_result(by_id, item):
    """校验单条结果，返回问题列表（空列表表示通过）。"""
    problems = []
    if not isinstance(item, dict):
        return ["result item must be a JSON object"]
    q = item.get("query")
    try:
        validate_query(q)
    except ModelError as exc:
        return [f"bad query: {exc}"]
    claimed = item.get("conclusion")
    if claimed not in CONCLUSIONS:
        problems.append(f"conclusion must be one of {list(CONCLUSIONS)}")
    prefix = item.get("prefix")
    if not isinstance(prefix, list) or not all(isinstance(p, str) for p in prefix):
        problems.append("prefix must be a list of event ids")
        return problems
    pset = set(prefix)
    if len(pset) != len(prefix):
        problems.append("prefix contains duplicate ids")
    unknown = sorted(p for p in pset if p not in by_id)
    if unknown:
        problems.append(f"prefix references unknown events: {unknown}")
        return problems
    if q["at"] not in by_id:
        problems.append(f"query anchors at unknown event {q['at']!r}")
        return problems
    observable = ancestors(by_id, [q["at"]])
    future = sorted(pset - observable)
    if future:
        problems.append(
            "prefix uses events not observable at the query anchor "
            f"(no back-proof from later work): {future}")
    for i in sorted(pset):
        for p in by_id[i].get("parents", []):
            if p not in pset:
                problems.append(f"prefix not closed: {i!r} needs parent {p!r}")
    if problems:
        return problems
    conclusion, _ = evaluate(by_id, pset, q)
    if conclusion != claimed:
        problems.append(
            f"replayed conclusion {conclusion!r} != claimed {claimed!r}")
    return problems


def run_check(doc):
    if not isinstance(doc, dict):
        raise ModelError("check document must be a JSON object")
    by_id = index_events(doc.get("log"))
    topo_order(by_id)
    results = doc.get("results")
    if not isinstance(results, list):
        raise ModelError("doc.results must be a list")
    out = []
    ok = True
    for item in results:
        problems = check_result(by_id, item)
        ok = ok and not problems
        q = item.get("query") if isinstance(item, dict) else None
        out.append({
            "query_id": q.get("id") if isinstance(q, dict) else None,
            "ok": not problems,
            "problems": problems,
        })
    return {"case": "check", "ok": ok, "results": out}
