"""QQ 上的 -help。Discord 的斜杠指令自带说明，不需要这个。"""
from nonebot.adapters import Message
from nonebot.params import CommandArg
from .helper.platform import COMMAND_START, qq_command, qq_help

matcher = qq_command("help", args="[指令名]", des="查看指令帮助，如-help tools")

def usage(name: str) -> str:
    args, des, _ = qq_help[name]
    return f"{COMMAND_START}{name}" + (f" {args}" if args else "") + (f"：{des}" if des else "")

def find_help(name: str) -> str:
    if name in qq_help:
        doc = qq_help[name][2]
        return usage(name) + (f"\n{doc}" if doc else "")
    prefix = f"{name}." if name else ""
    names = sorted(n for n in qq_help if n.startswith(prefix))
    if not names:
        return "未发现指令。"
    if name:
        return "\n".join(usage(n) for n in names)
    # 总表里同一组指令只列一行
    groups: dict[str, list[str]] = {}
    for n in names:
        group, dot, _ = n.partition(".") if not n.startswith("play.") else (n.rpartition(".")[0], ".", "")
        groups.setdefault(group + dot, []).append(n)
    lines = [usage(ns[0]) if not group.endswith(".") else
             f"{COMMAND_START}{group}" + " | ".join(n[len(group):] for n in ns) for group, ns in groups.items()]
    return "指令：\n" + "\n".join(lines) + f"\n使用{COMMAND_START}help 指令名查看详细用法，如{COMMAND_START}help play.cacason"

@matcher.handle()
async def help_handle(message: Message = CommandArg()):
    await matcher.send(find_help(message.extract_plain_text().strip().lstrip(COMMAND_START).rstrip(".")))
