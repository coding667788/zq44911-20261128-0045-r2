# signwindow —— 从签收日志验证本地审批凭条

纯 Python 3.12 标准库实现（Windows 普通 CPU 可运行），数据全部为本地合成夹具。
提供 UTF-8 JSON 命令行入口与独立校验器。

## 快速开始

```powershell
# replay：逐查询输出三值结论与可重走证据前缀
python -m signwindow replay fixtures\replay_case.json

# check：独立校验器重走 replay 输出（管道直连）
python -m signwindow replay fixtures\replay_case.json | python -m signwindow check -

# admit：为指定记录选成本最低的补强组合
python -m signwindow admit fixtures\admit_case.json

# 测试
python -m unittest discover -s tests -v
```

退出码：`0` 成功；`1` check 发现不一致；`2` 输入或模型错误。
所有输入输出均为 UTF-8 JSON（读取容忍 BOM，写出 `ensure_ascii=False`）。

## 数据模型

### 事件（event）

签收日志是事件列表，事件经 `parents` 指针构成**有向非循环链**（DAG；
加载时校验父指针存在、无环、id 唯一）。查询锚定在事件 `at` 上，只能观察
`at` 的祖先闭包，因此**不能用最终工单倒证早期资格**。

| kind      | 必填字段 | 语义 |
|-----------|----------|------|
| `ticket`  | `ticket`, `window:[lo,hi]`, `register:{本地签字者: 稳定人员ID}` | 合成票据：预置签收时间区间；登记声明决定稳定人员 ID |
| `qualify` | `person`, `versions:[lo,hi]`, `covers:[lo,hi]`，可选 `requires:[事件id]` | 资格回执：人员在某版本区间内的资格，只覆盖 `covers` 时间段；迟到的回执只可证明它与票据区间的**交集** |
| `sign`    | `ticket`, `local`, `version`, `time`, `copy` | 签收副本；重复签收用 `copy` 区分 |
| `retract` | `ticket`, `local`, `copy` | 撤回指定副本 |
| `endorse` | — | 背书事件，供 `qualify.requires` 引用 |

### 查询（query）

```json
{"id": "q1", "ticket": "T1", "local": "alice", "version": 2, "time": 12, "at": "e5"}
```

### 三值结论

* `valid`：前缀内存在未撤回签收副本，且存在资格回执覆盖
  （人员、版本、签收时刻 ∈ `covers ∩ window`），其 `requires` 背书同在前缀内；
* `invalid`：前缀内可判定不成立——签字者未登记、签收时刻在票据区间外、
  或所有匹配副本均已撤回（按当时的未撤回集合复核）；
* `unknown`：证据不足（尚无签收、尚无覆盖的资格回执、票据不存在等），
  后续事件可能补足。

旧观察锚定在各自的 `at` 上，仍按当时的未撤回集合复核；后续追加的事件
（包括 admit 的补强）不会改变旧结论。

## 命令

### `replay CASE`

输入 `{"case":"replay","log":[...],"queries":[...]}`。逐查询输出：

```json
{"query": {...}, "conclusion": "valid|invalid|unknown", "prefix": ["e1", "..."]}
```

`prefix` 是结论所依赖的最小闭合证据集（对 `parents` 闭合、全部可观察），
可由独立校验器重走。

### `check DOC`

输入 replay 的输出文档（`log` + `results`）。对每条结果校验：

1. 前缀内事件均可被查询锚点观察（拒绝用后续工单倒证）；
2. 前缀对 `parents` 闭合；
3. 仅凭前缀重走的结论与声称结论逐条一致。

输出 `{"ok": bool, "results": [{"query_id":..., "ok":..., "problems":[...]}]}`。

### `admit CASE`

输入在 replay 案例基础上增加：

```json
{
  "record":   {"ticket":"T1","local":"alice","version":2,"time":16,"at":"e8"},
  "candidates": [{"id":"c1","cost":5,"events":[...]}],   // 至多 20 条
  "options":    [["c1"], ["c4","c5"], ...]                // 每个选项独立成证
}
```

每个 option 是一组候选确认，把该组事件追加到日志后指定记录即达 `valid`
（加载时逐条验证）。选出候选子集 C 使得：

* C 非空，且对 C 中**任意一条**候选失效后，剩余集合内仍存在两个候选集合
  **互不相交**的选项 —— 即任意一条可选确认失效后仍达**双独立证明**；
* 总成本最低；并列时按候选 id 排序后的**字典序**最小
  （最好优先枚举，堆键为 `(成本, 排序id元组)`，性质对超集单调）。

输出选中的组合、总成本、记录结论与证据前缀、每条候选失效后的双证明见证、
追加的事件，以及**旧结论逐条不变**的复核结果（`old_unchanged`）。
无可行组合时输出 `{"status":"infeasible", ...}`。

## 目录结构

```
signwindow/     模型与三种 CASE（model / replay / admit / checker / cli）
fixtures/       合成夹具：replay_case.json、admit_case.json
tests/          unittest：含时间交与字典序的小型全枚举检查
```

## 测试要点

* `TimeIntersectionExhaustiveTest`：对 `[0,6)` 内全部区间与时刻做全枚举，
  `covered()` 与朴素集合交逐点一致；
* `SelectExhaustiveTest`：200 组随机小实例（≤7 候选）上，堆式选择器与
  暴力枚举 `(成本, 字典序)` 最优解逐一相同；
* `CheckerTest`：拒绝用锚点之后的事件倒证、拒绝未闭合前缀、拒绝错误结论；
* `AdmitFixtureTest`：最低成本组合、单点失效见证、旧结论逐条不变。
