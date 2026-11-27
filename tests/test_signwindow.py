"""signwindow 单元测试。

包含两个小型全枚举检查：
  * 时间交：covered() 与朴素集合交在全部小区间组合上逐点一致；
  * 字典序：select_reinforcement() 与暴力枚举 (成本, 字典序) 最优解一致。
"""
import json
import random
import subprocess
import sys
import unittest
from itertools import combinations
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from signwindow.admit import _property_ok, run_admit, select_reinforcement
from signwindow.checker import run_check
from signwindow.model import (INVALID, UNKNOWN, VALID, ModelError, covered,
                              index_events, topo_order)
from signwindow.replay import run_replay

FIXTURES = ROOT / "fixtures"


def load_fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class ReplayFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_replay(load_fixture("replay_case.json"))
        cls.conclusions = {r["query"]["id"]: r["conclusion"]
                           for r in cls.out["results"]}

    def test_three_valued_conclusions(self):
        expect = {
            "q1": VALID,    # 签收在预置区间内，资格回执覆盖交集
            "q2": INVALID,  # 唯一副本 c1 已撤回
            "q3": VALID,    # 重复签收副本 c2 未被撤回
            "q4": UNKNOWN,  # 时刻 16 超出当时唯一回执的覆盖交集
            "q5": VALID,    # 迟到的回执只证明交集 [15,20]，16 在其中
            "q6": INVALID,  # 签收时刻在票据预置区间之外
            "q7": INVALID,  # 本地签字者未在票据登记声明中
            "q8": UNKNOWN,  # 前缀内尚无签收
            "q9": UNKNOWN,  # 前缀内尚无 P2 的资格回执
            "q10": UNKNOWN, # 票据不存在
        }
        self.assertEqual(self.conclusions, expect)

    def test_old_observation_uses_then_unretracted_set(self):
        # 同一签收：撤回前观察为 valid，撤回后观察为 invalid。
        self.assertEqual(self.conclusions["q1"], VALID)
        self.assertEqual(self.conclusions["q2"], INVALID)

    def test_prefixes_are_closed_and_observable(self):
        log = self.out["log"]
        by_id = index_events(log)
        for r in self.out["results"]:
            prefix = set(r["prefix"])
            for i in prefix:
                for p in by_id[i].get("parents", []):
                    self.assertIn(p, prefix)

    def test_independent_checker_replays_prefixes(self):
        checked = run_check(self.out)
        self.assertTrue(checked["ok"],
                        [r for r in checked["results"] if not r["ok"]])


class CheckerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_replay(load_fixture("replay_case.json"))

    def _single(self, query_id, conclusion, prefix):
        item = next(r for r in self.out["results"]
                    if r["query"]["id"] == query_id)
        return run_check({"log": self.out["log"], "results": [{
            "query": item["query"], "conclusion": conclusion,
            "prefix": prefix}]})["results"][0]

    def test_rejects_back_proof_from_later_work(self):
        # q4 锚定在 e8；回执 e3 不是 e8 的祖先，不能用来倒证早期资格。
        item = next(r for r in self.out["results"] if r["query"]["id"] == "q4")
        res = run_check({"log": self.out["log"], "results": [{
            "query": item["query"], "conclusion": VALID,
            "prefix": ["e1", "e2", "e3", "e8"]}]})["results"][0]
        self.assertFalse(res["ok"])
        self.assertTrue(any("not observable" in p for p in res["problems"]))

    def test_rejects_unclosed_prefix(self):
        res = self._single("q1", VALID, ["e2", "e5"])  # 缺 e1
        self.assertFalse(res["ok"])
        self.assertTrue(any("not closed" in p for p in res["problems"]))

    def test_rejects_wrong_conclusion(self):
        item = next(r for r in self.out["results"] if r["query"]["id"] == "q1")
        res = self._single("q1", UNKNOWN, item["prefix"])
        self.assertFalse(res["ok"])
        self.assertTrue(any("!=" in p for p in res["problems"]))


class TimeIntersectionExhaustiveTest(unittest.TestCase):
    """小型全枚举：时间交与朴素集合交逐点一致。"""

    def test_covered_matches_naive_intersection(self):
        for clo in range(6):
            for chi in range(clo, 6):
                for wlo in range(6):
                    for whi in range(wlo, 6):
                        naive_set = (set(range(clo, chi + 1))
                                     & set(range(wlo, whi + 1)))
                        for t in range(6):
                            self.assertEqual(
                                covered([clo, chi], [wlo, whi], t),
                                t in naive_set,
                                f"covers=[{clo},{chi}] window=[{wlo},{whi}] t={t}")

    def test_late_receipt_proves_only_intersection(self):
        # 迟到回执 covers=[15,25]，票据预置 window=[10,20]。
        self.assertFalse(covered([15, 25], [10, 20], 14))
        self.assertTrue(covered([15, 25], [10, 20], 15))
        self.assertTrue(covered([15, 25], [10, 20], 20))
        self.assertFalse(covered([15, 25], [10, 20], 21))


class AdmitFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.out = run_admit(load_fixture("admit_case.json"))

    def test_min_cost_selection(self):
        self.assertEqual(self.out["status"], "ok")
        self.assertEqual(self.out["chosen"], ["c1", "c2", "c4", "c5"])
        self.assertEqual(self.out["cost"], 15)

    def test_record_reaches_valid(self):
        self.assertEqual(self.out["record_conclusion"], VALID)

    def test_witness_survives_any_single_failure(self):
        for c, pair in self.out["witness"].items():
            self.assertEqual(len(pair), 2)
            self.assertFalse(set(pair[0]) & set(pair[1]),
                             f"witness options for {c} must be disjoint")
            self.assertNotIn(c, pair[0])
            self.assertNotIn(c, pair[1])

    def test_old_conclusions_unchanged_item_by_item(self):
        self.assertTrue(self.out["old_unchanged"])
        got = {r["query_id"]: r["conclusion"] for r in self.out["old_results"]}
        self.assertEqual(got, {"q1": VALID, "q4": UNKNOWN,
                               "q5": VALID, "q9": UNKNOWN})


class SelectExhaustiveTest(unittest.TestCase):
    """小型全枚举：字典序——堆式最好优先与暴力枚举的最优解一致。"""

    @staticmethod
    def brute_force(costs, options):
        ids = sorted(costs)
        pos = {c: i for i, c in enumerate(ids)}
        opt_masks = []
        for opt in options:
            m = 0
            for c in opt:
                m |= 1 << pos[c]
            opt_masks.append(m)
        best = None
        for r in range(1, len(ids) + 1):
            for combo in combinations(ids, r):
                mask = 0
                for c in combo:
                    mask |= 1 << pos[c]
                if not _property_ok(mask, opt_masks):
                    continue
                key = (sum(costs[c] for c in combo), combo)
                if best is None or key < best[0]:
                    best = (key, list(combo))
        return best[1] if best else None

    def test_matches_brute_force_on_small_instances(self):
        rng = random.Random(20261128)
        for trial in range(200):
            n = rng.randint(1, 7)
            ids = [f"c{i}" for i in range(n)]
            costs = {c: rng.randint(0, 9) for c in ids}
            options = []
            for _ in range(rng.randint(1, 8)):
                k = rng.randint(1, n)
                options.append(sorted(rng.sample(ids, k)))
            got = select_reinforcement(costs, options)
            want = self.brute_force(costs, options)
            self.assertEqual(got, want,
                             f"trial={trial} costs={costs} options={options}")

    def test_lexicographic_tie_break(self):
        # 两组合同成本：应选 id 字典序最小者。
        costs = {"a": 1, "b": 1, "c": 1, "d": 1}
        options = [["a"], ["b"], ["c"], ["d"]]
        self.assertEqual(select_reinforcement(costs, options),
                         ["a", "b", "c"])

    def test_infeasible(self):
        costs = {"a": 1, "b": 1}
        options = [["a"], ["b"]]
        self.assertIsNone(select_reinforcement(costs, options))


class DagTest(unittest.TestCase):
    def test_cycle_rejected(self):
        events = [
            {"id": "x", "kind": "endorse", "parents": ["y"]},
            {"id": "y", "kind": "endorse", "parents": ["x"]},
        ]
        by_id = index_events(events)
        with self.assertRaises(ModelError):
            topo_order(by_id)

    def test_unknown_parent_rejected(self):
        with self.assertRaises(ModelError):
            index_events([{"id": "x", "kind": "endorse", "parents": ["ghost"]}])


class CliTest(unittest.TestCase):
    def _run(self, *args, stdin=None):
        return subprocess.run(
            [sys.executable, "-m", "signwindow", *args],
            cwd=ROOT, input=stdin, capture_output=True, text=True,
            encoding="utf-8")

    def test_replay_then_check_roundtrip(self):
        proc = self._run("replay", str(FIXTURES / "replay_case.json"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        doc = json.loads(proc.stdout)
        self.assertEqual(len(doc["results"]), 10)
        proc2 = self._run("check", "-", stdin=proc.stdout)
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertTrue(json.loads(proc2.stdout)["ok"])

    def test_admit_cli(self):
        proc = self._run("admit", str(FIXTURES / "admit_case.json"))
        self.assertEqual(proc.returncode, 0, proc.stderr)
        out = json.loads(proc.stdout)
        self.assertEqual(out["chosen"], ["c1", "c2", "c4", "c5"])

    def test_check_exit_code_on_tampered_doc(self):
        proc = self._run("replay", str(FIXTURES / "replay_case.json"))
        doc = json.loads(proc.stdout)
        doc["results"][0]["conclusion"] = "unknown"  # 篡改结论
        proc2 = self._run("check", "-", stdin=json.dumps(doc))
        self.assertEqual(proc2.returncode, 1)
        self.assertFalse(json.loads(proc2.stdout)["ok"])


if __name__ == "__main__":
    unittest.main()
