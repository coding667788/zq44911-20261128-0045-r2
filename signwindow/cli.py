"""UTF-8 JSON 命令行入口。

用法：
  python -m signwindow replay <case.json|->   逐查询输出三值结论与证据前缀
  python -m signwindow admit  <case.json|->   选出成本最低的补强组合
  python -m signwindow check  <doc.json|->    独立校验器重走 replay 输出

省略路径或传 "-" 时从标准输入读取。输出为 UTF-8 JSON（ensure_ascii=False）。
退出码：0 成功；1 check 发现不一致；2 输入或模型错误。
"""
from __future__ import annotations

import json
import sys

from .admit import run_admit
from .checker import run_check
from .model import ModelError
from .replay import run_replay

COMMANDS = {"replay": run_replay, "admit": run_admit, "check": run_check}


def _read(path):
    if path == "-":
        return sys.stdin.read()
    with open(path, "r", encoding="utf-8-sig") as fh:
        return fh.read()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    if not argv or argv[0] not in COMMANDS:
        sys.stderr.write(
            "usage: python -m signwindow {replay|admit|check} [case.json|-]\n")
        return 2
    cmd = argv[0]
    path = argv[1] if len(argv) > 1 else "-"
    try:
        doc = json.loads(_read(path))
        out = COMMANDS[cmd](doc)
    except ModelError as exc:
        sys.stderr.write(json.dumps({"error": str(exc)}, ensure_ascii=False) + "\n")
        return 2
    except (OSError, json.JSONDecodeError) as exc:
        sys.stderr.write(json.dumps(
            {"error": f"cannot read input: {exc}"}, ensure_ascii=False) + "\n")
        return 2
    sys.stdout.write(json.dumps(out, ensure_ascii=False, indent=2) + "\n")
    if cmd == "check" and not out.get("ok"):
        return 1
    return 0
