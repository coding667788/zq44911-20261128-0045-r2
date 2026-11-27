"""核心模型：事件校验、有向非循环链、前缀求值。

事件（event）是签收日志的基本单元，通过 parents 指针构成有向非循环链。
查询（query）锚定在事件 at 上，只能观察 at 的祖先闭包，因此无法
用最终工单倒证早期资格。求值输出三值结论：valid / invalid / unknown。
"""
from __future__ import annotations

import heapq

VALID = "valid"
INVALID = "invalid"
UNKNOWN = "unknown"
CONCLUSIONS = (VALID, INVALID, UNKNOWN)

KINDS = ("ticket", "qualify", "sign", "retract", "endorse")


class ModelError(Exception):
    """输入数据不符合模型约束。"""


def _is_int(x):
    return isinstance(x, int) and not isinstance(x, bool)


def _need(ev, *fields):
    for f in fields:
        if f not in ev:
            raise ModelError(f"event {ev.get('id')!r} missing field {f!r}")


def _check_interval(name, value):
    if (not isinstance(value, list) or len(value) != 2
            or not all(_is_int(x) for x in value) or value[0] > value[1]):
        raise ModelError(
            f"{name} must be [lo, hi] of ints with lo <= hi, got {value!r}")


def _check_str(ev, field):
    if not isinstance(ev[field], str) or not ev[field]:
        raise ModelError(f"event {ev.get('id')!r}: {field} must be a non-empty string")


def validate_event(ev):
    if not isinstance(ev, dict):
        raise ModelError("event must be a JSON object")
    _need(ev, "id", "kind")
    if not isinstance(ev["id"], str) or not ev["id"]:
        raise ModelError("event id must be a non-empty string")
    kind = ev["kind"]
    if kind not in KINDS:
        raise ModelError(f"event {ev['id']!r}: unknown kind {kind!r}")
    parents = ev.get("parents", [])
    if not isinstance(parents, list) or not all(isinstance(p, str) for p in parents):
        raise ModelError(f"event {ev['id']!r}: parents must be a list of event ids")
    if kind == "ticket":
        # 票据：预置签收时间区间 window；登记声明 register 把签字者本地 ID
        # 映射到稳定人员 ID。
        _need(ev, "ticket", "window", "register")
        _check_str(ev, "ticket")
        _check_interval("window", ev["window"])
        reg = ev["register"]
        if (not isinstance(reg, dict) or not reg or not all(
                isinstance(k, str) and k and isinstance(v, str) and v
                for k, v in reg.items())):
            raise ModelError(
                f"event {ev['id']!r}: register must map local signer ids "
                "to stable person ids")
    elif kind == "qualify":
        # 资格回执：人员 person 在版本区间 versions 内持有资格，实际覆盖
        # 时间区间 covers（迟到的回执只能证明它与票据区间的交集）。
        _need(ev, "person", "versions", "covers")
        _check_str(ev, "person")
        _check_interval("versions", ev["versions"])
        _check_interval("covers", ev["covers"])
        req = ev.get("requires", [])
        if not isinstance(req, list) or not all(isinstance(r, str) for r in req):
            raise ModelError(f"event {ev['id']!r}: requires must be a list of event ids")
    elif kind == "sign":
        # 签收：本地签字者 local 在时刻 time、版本 version 签收票据，
        # copy 区分重复签收的副本。
        _need(ev, "ticket", "local", "version", "time", "copy")
        _check_str(ev, "ticket")
        _check_str(ev, "local")
        _check_str(ev, "copy")
        if not _is_int(ev["version"]) or not _is_int(ev["time"]):
            raise ModelError(f"event {ev['id']!r}: version/time must be ints")
    elif kind == "retract":
        # 撤回：按 (ticket, local, copy) 撤回指定副本。
        _need(ev, "ticket", "local", "copy")
        _check_str(ev, "ticket")
        _check_str(ev, "local")
        _check_str(ev, "copy")
    # kind == "endorse"：背书事件，仅供 qualify.requires 引用，无额外字段。


def index_events(events):
    """校验事件列表并返回 {id: event}。拒绝重复 id 与悬空父指针。"""
    if not isinstance(events, list):
        raise ModelError("log must be a list of events")
    by_id = {}
    for ev in events:
        validate_event(ev)
        if ev["id"] in by_id:
            raise ModelError(f"duplicate event id {ev['id']!r}")
        by_id[ev["id"]] = ev
    for ev in events:
        for p in ev.get("parents", []):
            if p not in by_id:
                raise ModelError(
                    f"event {ev['id']!r} references unknown parent {p!r}")
    return by_id


def topo_order(by_id):
    """Kahn 拓扑排序（按 id 字典序打破并列）；发现环时抛 ModelError。"""
    indeg = {}
    children = {}
    for i, ev in by_id.items():
        parents = sorted(set(ev.get("parents", [])))
        indeg[i] = len(parents)
        for p in parents:
            children.setdefault(p, []).append(i)
    ready = [i for i, d in indeg.items() if d == 0]
    heapq.heapify(ready)
    order = []
    while ready:
        i = heapq.heappop(ready)
        order.append(i)
        for c in children.get(i, []):
            indeg[c] -= 1
            if indeg[c] == 0:
                heapq.heappush(ready, c)
    if len(order) != len(by_id):
        raise ModelError("event graph contains a cycle (must be a DAG)")
    return order


def ancestors(by_id, ids):
    """ids 的祖先闭包（含自身），即从这些事件可观察到的事件集合。"""
    seen = set()
    stack = list(ids)
    while stack:
        i = stack.pop()
        if i in seen:
            continue
        if i not in by_id:
            raise ModelError(f"unknown event id {i!r}")
        seen.add(i)
        stack.extend(by_id[i].get("parents", []))
    return seen


def validate_query(q):
    if not isinstance(q, dict):
        raise ModelError("query must be a JSON object")
    for f in ("ticket", "local", "at"):
        if not isinstance(q.get(f), str) or not q.get(f):
            raise ModelError(f"query missing non-empty string field {f!r}")
    for f in ("version", "time"):
        if not _is_int(q.get(f)):
            raise ModelError(f"query field {f!r} must be an int")


def covered(covers, window, time):
    """签收时刻 time 是否落在 回执覆盖区间 ∩ 票据预置区间 内。

    迟到的资格回执只可证明它实际覆盖的交集：覆盖区间先与票据预置
    区间求交，再判断签收时刻是否落在交集中。
    """
    lo = max(covers[0], window[0])
    hi = min(covers[1], window[1])
    return lo <= time <= hi


def evaluate(by_id, prefix, query):
    """在已闭合前缀 prefix 上求值 query。

    返回 (三值结论, 证据事件 id 集合)。证据集合对 parents 闭合，
    可由独立校验器原样重走得到同一结论。
    """
    events = [by_id[i] for i in prefix]
    tickets = [e for e in events
               if e["kind"] == "ticket" and e["ticket"] == query["ticket"]]
    if not tickets:
        return UNKNOWN, set()
    ticket = min(tickets, key=lambda e: e["id"])
    base = ancestors(by_id, [ticket["id"]])
    window = ticket["window"]
    reg = ticket["register"]

    # 稳定人员 ID 由票据中的登记声明决定。
    if query["local"] not in reg:
        return INVALID, base
    person = reg[query["local"]]

    # 签收必须使用票据预置的时间区间。
    if not (window[0] <= query["time"] <= window[1]):
        return INVALID, base

    signs = [e for e in events if e["kind"] == "sign"
             and e["ticket"] == query["ticket"]
             and e["local"] == query["local"]
             and e["version"] == query["version"]
             and e["time"] == query["time"]]
    retracted = {(e["local"], e["copy"]) for e in events
                 if e["kind"] == "retract" and e["ticket"] == query["ticket"]}
    alive = [s for s in signs if (s["local"], s["copy"]) not in retracted]

    if not alive:
        if not signs:
            return UNKNOWN, base
        # 所有匹配副本均已撤回：按当时的未撤回集合复核为无效。
        sign = min(signs, key=lambda e: e["id"])
        ret = min((e for e in events if e["kind"] == "retract"
                   and e["ticket"] == query["ticket"]
                   and e["local"] == sign["local"]
                   and e["copy"] == sign["copy"]),
                  key=lambda e: e["id"])
        return INVALID, ancestors(by_id, [ticket["id"], sign["id"], ret["id"]])

    sign = min(alive, key=lambda e: e["id"])
    evidence = ancestors(by_id, [ticket["id"], sign["id"]])

    # 资格随版本变化：回执的版本区间须覆盖签收版本，覆盖区间与票据
    # 区间的交集须覆盖签收时刻；requires 引用的背书须同在前缀内。
    quals = [e for e in events if e["kind"] == "qualify"
             and e["person"] == person
             and e["versions"][0] <= query["version"] <= e["versions"][1]
             and covered(e["covers"], window, query["time"])
             and all(r in prefix for r in e.get("requires", []))]
    if not quals:
        return UNKNOWN, evidence
    qual = min(quals, key=lambda e: e["id"])
    evidence |= ancestors(by_id, [qual["id"]])
    evidence |= ancestors(by_id, list(qual.get("requires", [])))
    return VALID, evidence
