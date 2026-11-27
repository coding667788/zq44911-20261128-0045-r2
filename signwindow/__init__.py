"""signwindow —— 从签收日志验证本地审批凭条。

仅依赖 Python 3.12 标准库。子模块：

- model   事件校验、有向非循环链（DAG）、前缀求值（三值结论）
- replay  replay CASE：逐查询输出三值结论与可重走证据前缀
- admit   admit CASE：成本最低的补强组合（任一可选确认失效后仍双独立证明）
- checker 独立校验器：仅凭日志 + 前缀重走结论
- cli     UTF-8 JSON 命令行入口
"""

__version__ = "1.0.0"
