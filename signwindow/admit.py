"""admit CASE：为指定记录挑选成本最低的补强组合。

输入：
  {"case": "admit", "log": [...], "queries": [...], "record": query,
   "candidates": [{"id": ..., "cost": int>=0, "events": [event...]}...],  # <= 20
   "options": [[candidate-id...]...]}   # 每个选项独立成证

语义：每个 option 是一组候选确认，把该组事件追加到日志后，指定记录
（record）即达 valid。要求选出候选子集 C（非空）使得：对 C 中任意一条
候选 c，C \\ {c} 内仍存在两个候选集合互不相交的选项 —— 即任意一条可选
确认失效后，指定记录仍达双独立证明。目标：总成本最低；并列时按候选 id
排序后的字典序最小。追加事件后旧查询结论必须逐条不变（旧观察锚定在
各自的 at 上，结构上不受后续事件影响，此处逐条复核并输出）。
"""
from __future__ import annotations

from heapq import heappop, heappush

from .model import (VALID, ModelError, ancestors, evaluate, index_events,
                    topo_order, validate_query)
from .replay import run_replay

MAX_CANDIDATES = 20


def _property_ok(mask, opt_masks):
    """mask 表示的候选集合是否满足冗余性质。

    性质：集合非空，且对其中任意一位（候选失效），剩余集合内仍存在
    两个互不相交的证明选项（双独立证明）。
    """
    if mask == 0:
        return False
    fam = [m for m in opt_masks if m & ~mask == 0]
    m = mask
    while m:
        bit = m & (-m)
        m ^= bit
        avail = [o for o in fam if not o & bit]
        found = False
        for i in range(len(avail)):
            for j in range(i + 1, len(avail)):
                if avail[i] & avail[j] == 0:
                    found = True
                    break
            if found:
                break
        if not found:
            return False
    return True


def select_reinforcement(costs, options, pop_limit=2_000_000):
    """选出成本最低的补强组合。

    costs: {候选 id: 非负整数成本}；options: [候选 id 的非空列表]，
    每个选项独立成证。返回按 id 排序的选中候选列表；无可行组合返回
    None。采用最好优先枚举：堆键为 (总成本, 排序 id 元组)，性质对超
    集单调，因此第一个可行子集即 (成本, 字典序) 最优。
    """
    ids = sorted(costs)
    n = len(ids)
    if n > MAX_CANDIDATES:
        raise ModelError(
            f"at most {MAX_CANDIDATES} candidates allowed, got {n}")
    pos = {cid: i for i, cid in enumerate(ids)}
    opt_masks = []
    for opt in options:
        if not isinstance(opt, list) or not opt:
            raise ModelError("option must be a non-empty list of candidate ids")
        mask = 0
        for cid in opt:
            if cid not in pos:
                raise ModelError(f"option references unknown candidate {cid!r}")
            mask |= 1 << pos[cid]
        opt_masks.append(mask)
    heap = [(0, (), 0, 0)]  # (成本, 排序 id 元组, 位掩码, 起始下标)
    pops = 0
    while heap:
        cost, key, mask, start = heappop(heap)
        pops += 1
        if pops > pop_limit:
            raise ModelError("selection search exhausted (pop limit)")
        if _property_ok(mask, opt_masks):
            return [ids[i] for i in range(n) if mask >> i & 1]
        for i in range(start, n):
            child = mask | (1 << i)
            heappush(heap, (cost + costs[ids[i]], key + (ids[i],), child, i + 1))
    return None


def run_admit(case):
    if not isinstance(case, dict):
        raise ModelError("case must be a JSON object")
    log = case.get("log")
    by_id = index_events(log)
    topo_order(by_id)
    queries = case.get("queries", [])
    if not isinstance(queries, list):
        raise ModelError("case.queries must be a list")
    record = case.get("record")
    validate_query(record)
    if record["at"] not in by_id:
        raise ModelError("record anchors at unknown event")
    candidates = case.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise ModelError("case.candidates must be a non-empty list")
    options = case.get("options")
    if not isinstance(options, list) or not options:
        raise ModelError("case.options must be a non-empty list")

    # 旧结论：追加任何事件之前的逐条结果。
    old_results = run_replay({"log": log, "queries": queries})["results"]

    costs = {}
    cand_events = {}
    for cand in candidates:
        if not isinstance(cand, dict):
            raise ModelError("candidate must be a JSON object")
        cid = cand.get("id")
        if not isinstance(cid, str) or not cid:
            raise ModelError("candidate id must be a non-empty string")
        if cid in costs:
            raise ModelError(f"duplicate candidate id {cid!r}")
        cost = cand.get("cost")
        if not isinstance(cost, int) or isinstance(cost, bool) or cost < 0:
            raise ModelError(
                f"candidate {cid!r}: cost must be a non-negative int")
        evs = cand.get("events")
        if not isinstance(evs, list) or not evs:
            raise ModelError(f"candidate {cid!r}: events must be a non-empty list")
        costs[cid] = cost
        cand_events[cid] = evs

    base_prefix = ancestors(by_id, [record["at"]])

    def extended(cand_ids):
        evs = [e for cid in cand_ids for e in cand_events[cid]]
        ext = index_events(list(log) + evs)
        topo_order(ext)
        prefix = set(base_prefix)
        prefix |= ancestors(ext, [e["id"] for e in evs])
        return ext, prefix

    def proves(cand_ids):
        ext, prefix = extended(cand_ids)
        conclusion, _ = evaluate(ext, prefix, record)
        return conclusion == VALID

    for opt in options:
        if not isinstance(opt, list) or not opt:
            raise ModelError("each option must be a non-empty list of candidate ids")
        for cid in opt:
            if cid not in costs:
                raise ModelError(f"option references unknown candidate {cid!r}")
        if not proves(opt):
            raise ModelError(f"option {opt!r} does not prove the record")

    chosen = select_reinforcement(costs, options)
    if chosen is None:
        return {
            "case": "admit",
            "status": "infeasible",
            "record": record,
            "record_conclusion": evaluate(by_id, base_prefix, record)[0],
        }

    # 见证：对每条选中候选，给出其失效后仍存的两个互不相交选项。
    chosen_set = set(chosen)
    witness = {}
    for c in chosen:
        avail = [opt for opt in options
                 if c not in opt and set(opt) <= chosen_set]
        pair = None
        for i in range(len(avail)):
            for j in range(i + 1, len(avail)):
                if not (set(avail[i]) & set(avail[j])):
                    pair = (sorted(avail[i]), sorted(avail[j]))
                    break
            if pair:
                break
        witness[c] = list(pair)

    appended = [e for cid in chosen for e in cand_events[cid]]
    new_log = list(log) + appended
    new_results = run_replay({"log": new_log, "queries": queries})["results"]
    unchanged = all(a["conclusion"] == b["conclusion"]
                    for a, b in zip(old_results, new_results))
    ext, prefix = extended(chosen)
    record_conclusion, record_evidence = evaluate(ext, prefix, record)
    return {
        "case": "admit",
        "status": "ok",
        "chosen": chosen,
        "cost": sum(costs[c] for c in chosen),
        "record": record,
        "record_conclusion": record_conclusion,
        "record_prefix": sorted(record_evidence),
        "witness": witness,
        "appended_events": appended,
        "old_results": [{"query_id": r["query"].get("id"),
                         "conclusion": r["conclusion"]}
                        for r in new_results],
        "old_unchanged": unchanged,
    }
