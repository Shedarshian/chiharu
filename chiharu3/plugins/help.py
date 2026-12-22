"""帮助和游戏大厅，做法与 chiharu1 相同：指令按名字分组，-help 组名 列出这一组。

文字在 helper/help_text.py 里。QQ 的指令来自 qq_command，Discord 的指令来自各个 on_slash_command。
"""
import re
from nonebot.adapters.discord.api import StringOption, SubCommandGroupOption, SubCommandOption
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.adapters.discord.commands.storage import _application_command_storage
from nonebot.params import Depends
from .helper.help_text import HELP_DES, HelpGroup, game_center, help_groups
from .helper.platform import COMMAND_START, CommandHelp, qq_aliases, qq_command, qq_help, respond
from .tools import get_text

NOT_FOUND = "未发现指令。"
HIDDEN = {"test", "dragon", "solver", "play.maj"} # 还不能用或只用来测试，不在帮助里显示的斜杠指令
ORDER = 999

def discord_help() -> dict[str, CommandHelp]:
    """从注册了的斜杠指令得到各条指令的说明，指令名同样用 . 分割。"""
    ret: dict[str, CommandHelp] = {}
    def walk(name: str, des: str, options):
        if name in HIDDEN:
            return
        options = options or []
        subs = [o for o in options if isinstance(o, (SubCommandOption, SubCommandGroupOption))]
        for sub in subs:
            walk(f"{name}.{sub.name}", sub.description, sub.options)
        if subs:
            return
        args = " ".join(o.name if o.required else f"[{o.name}]" for o in options)
        # 两个平台同名的指令共用详细说明，否则列出各个参数
        shared = qq_help.get(qq_aliases.get(name, name))
        doc = shared.doc if shared else ""
        if name == "help":
            des = HELP_DES
        ret[name] = CommandHelp(args, des, "\n".join(
            [doc or des] + [f"{o.name}：{o.description}" for o in options]), ORDER if name == "help" else 0)
    for config in _application_command_storage.values():
        walk(config.name, config.description or "", config.options if isinstance(config.options, list) else [])
    return ret

def to_discord(text: str) -> str:
    "把文本里的 -play.bw.begin 换成 /play bw begin"
    names = {config.name for config in _application_command_storage.values()}
    def replace(match: re.Match[str]) -> str:
        name = match.group(1)
        return "/" + name.replace(".", " ") if name.split(".")[0] in names else match.group()
    return re.sub(r"(?<![\w\-*/])-([a-z]\w*(?:\.\w+)*)(?![\w,])", replace, text, flags=re.ASCII)

def line(name: str, entry: CommandHelp | HelpGroup) -> str:
    if isinstance(entry, HelpGroup):
        return f"{COMMAND_START}{name}：{entry.short_des}"
    return f"{COMMAND_START}{name}{' ' * bool(entry.args)}{entry.args}：{entry.des}"

def parent(name: str) -> str:
    return name.rpartition(".")[0]

def find_help(name: str, discord: bool = False) -> str:
    commands = discord_help() if discord else qq_help
    # 这个平台上有指令的组。me 这样只有文字的组总是显示
    used = {""}
    for command in commands:
        while command:
            used.add(command := parent(command))
    groups = {n: g for n, g in help_groups.items() if n in used or "." not in n}
    groups |= {n: HelpGroup("") for n in used - groups.keys()}
    if name not in groups and name not in commands:
        # 别名，以及省略了 play 的游戏名
        full = qq_aliases.get(name, name)
        same = [full, *(alias for alias, n in qq_aliases.items() if n == full), f"play.{name}"]
        name = next((n for n in same if n in groups or n in commands), name)
    if name in groups:
        # 同名时指令的一行说明优先，如 game 既是指令又是一组
        entries: dict[str, CommandHelp | HelpGroup] = {**groups, **commands}
        children = [(n, e) for n, e in entries.items() if n and (
            parent(n) == name and not (n in groups and groups[n].hide_in_parent)
            or n in groups and name in groups[n].parents)]
        children.sort(key=lambda x: x[1].order)
        des = groups[name].des or groups[name].short_des
        text = "\n".join(([des] if des else []) + [line(n, e) for n, e in children])
        if discord: # 这一行不是斜杠指令，只能用 /help 查看
            text = re.sub(r"^-(code|me)：", r"/help \1：", text, flags=re.M)
    elif name in commands:
        entry = commands[name]
        text = f"{COMMAND_START}{name}{' ' * bool(entry.args)}{entry.args}\n{entry.doc or entry.des}"
    else:
        return NOT_FOUND
    return to_discord(text) if discord else text

def find_game(name: str, discord: bool = False) -> str:
    text = game_center.get(name, "game not found")
    return to_discord(text) if discord else text

def normalize(name: str) -> str:
    "-tools.cal、/tools cal、tools.cal 都可以"
    return ".".join(name.strip().lstrip("-/").replace(".", " ").split())

slash_help = on_slash_command(name="help",
    description="查看指令帮助",
    options=[StringOption(
        name="command",
        description="指令名，如 tools，不填则列出全部",
    )])
@slash_help.handle()
async def slash_help_handle(command: CommandOption[str | None]):
    await respond(slash_help, find_help(normalize(command or ""), True))
qq_help_matcher = qq_command("help", args="指令名", des=HELP_DES, order=ORDER,
    doc="查询指令帮助。指令名不需要前缀\"-\"。")
@qq_help_matcher.handle()
async def qq_help_handle(text: str = Depends(get_text)):
    await qq_help_matcher.send(find_help(normalize(text)))

slash_game = on_slash_command(name="game",
    description="七海千春游戏大厅",
    options=[StringOption(
        name="name",
        description="游戏名，不填则显示大厅",
    )])
@slash_game.handle()
async def slash_game_handle(name: CommandOption[str | None]):
    await respond(slash_game, find_game((name or "").strip(), True))
qq_game = qq_command("game", des=help_groups["game"].short_des)
@qq_game.handle()
async def qq_game_handle(text: str = Depends(get_text)):
    await qq_game.send(find_game(text))
