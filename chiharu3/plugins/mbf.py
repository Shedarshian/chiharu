"""脚本语言 mbf。解释器在 helper/mbf.py，语言说明在 helper/help_text.py。"""
import asyncio, getopt, json, shlex
from concurrent.futures import CancelledError, TimeoutError
from nonebot.adapters.discord.api import StringOption, SubCommandOption
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.params import Depends
from .helper.helper import User, getUser, rel
from .helper.mbf import Result, run
from .helper.platform import is_superuser, qq_command, respond
from .tools import get_text

MAX_OUTPUT = 1000
code_options = [
    StringOption(
        name="code",
        description="mbf程序",
        required=True,
    ),
    StringOption(
        name="stdin",
        description="standard input",
    )]
matcher = on_slash_command(name="mbf",
    description="modified brainf**k",
    options=[
        SubCommandOption(
            name="run",
            description="运行mbf程序",
            options=code_options),
        SubCommandOption(
            name="time",
            description="返回mbf程序的运行时间",
            options=code_options),
        SubCommandOption(
            name="sub",
            description="存入mbf子程序",
            options=[StringOption(
                name="name",
                description="子程序名，一个小写字母",
                required=True,
            ),
            StringOption(
                name="code",
                description="子程序内容，不填则只修改描述",
            ),
            StringOption(
                name="description",
                description="描述",
            )]),
        SubCommandOption(
            name="check",
            description="查看mbf子程序内容",
            options=[StringOption(
                name="name",
                description="子程序名",
                required=True,
            )]),
        SubCommandOption(
            name="ls",
            description="列出所有mbf子程序"),
    ])

# 以下是两个平台共用的部分

def load() -> dict[str, list[str]]:
    "子程序名: [内容, 描述]"
    try:
        with open(rel("mbfSub.json"), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}
def save(subs: dict[str, list[str]]):
    with open(rel("mbfSub.json"), "w", encoding="utf-8") as f:
        json.dump(subs, f, ensure_ascii=False, indent=4)

async def execute(code: str, stdin: str) -> Result | None:
    "None 表示超时"
    subs = {name: content for name, (content, _) in load().items() if content}
    try:
        return await asyncio.wrap_future(run(code, stdin, subs)) # type: ignore
    except (TimeoutError, CancelledError):
        return None

async def run_code(code: str, stdin: str) -> str:
    result = await execute(code, stdin)
    if result is None:
        return "time out!"
    lines = [result.message] if result.message else []
    if len(result.output) > MAX_OUTPUT:
        lines.append("stdout too long!")
    lines.append("程序输出结果：\n" + result.output[:MAX_OUTPUT] if result.output else "No Output!")
    return "\n".join(lines)

async def time_code(code: str, stdin: str) -> str:
    result = await execute(code, stdin)
    if result is None:
        return "time out!"
    return (result.message + "\n" if result.message else "") + str(result.runtime)

def save_sub(user: User, name: str, content: str | None, description: str | None) -> str:
    if len(name) != 1:
        return "子程序名只能是一个字符。"
    if not name.islower() and not is_superuser(user):
        return "小写字母子程序可随意使用，欲存入非小写字母子程序请联系维护者shedarshian@gmail.com~"
    if content is None and description is None:
        return "请输入子程序内容。"
    subs = load()
    if content is None and name not in subs:
        return "未找到子程序。"
    old_content, old_description = subs.get(name, ["", ""])
    subs[name] = [old_content if content is None else content,
                  old_description if description is None else description]
    save(subs)
    return f"Successfully Saved sub {name} !"

def check_sub(name: str) -> str:
    if name not in (subs := load()):
        return "未找到子程序。"
    return "Sub content is:\n%s\nDescription:\n%s" % tuple(subs[name])

def list_subs() -> str:
    "没有写描述的小写字母子程序不列出"
    return "\n".join(sorted(f"{name}  {description or '无描述'}" for name, (_, description) in load().items()
        if description or not name.islower())) or "没有带描述的子程序。"

# Discord

@matcher.handle_sub_command("run")
async def run1(code: CommandOption[str], stdin: CommandOption[str | None]):
    await matcher.send_deferred_response()
    await matcher.edit_response(await run_code(code, stdin or ""))
@matcher.handle_sub_command("time")
async def time1(code: CommandOption[str], stdin: CommandOption[str | None]):
    await matcher.send_deferred_response()
    await matcher.edit_response(await time_code(code, stdin or ""))
@matcher.handle_sub_command("sub")
async def sub1(name: CommandOption[str], code: CommandOption[str | None], description: CommandOption[str | None],
               user: User = Depends(getUser)):
    await matcher.send_response(save_sub(user, name, code, description))
@matcher.handle_sub_command("check")
async def check1(name: CommandOption[str]):
    await respond(matcher, check_sub(name))
@matcher.handle_sub_command("ls")
async def ls1():
    await respond(matcher, list_subs())

# QQ

CODE_ARGS = "程序 [换行后输入stdin]"
qq_run = qq_command("mbf.run", args=CODE_ARGS, des="运行mbf程序",
    doc="运行mbf程序。第二行起的内容作为standard input。\n使用-help mbf查看语言解释。")
@qq_run.handle()
async def qq_run_handle(text: str = Depends(get_text)):
    if not text:
        await qq_run.finish("请输入程序。使用-help mbf查看语言解释。")
    code, _, stdin = text.replace("\r", "").partition("\n")
    await qq_run.send(await run_code(code, stdin))
qq_time = qq_command("mbf.time", args=CODE_ARGS, des="返回mbf程序的运行时间",
    doc="返回mbf程序的运行时间。第二行起的内容作为standard input。")
@qq_time.handle()
async def qq_time_handle(text: str = Depends(get_text)):
    if not text:
        await qq_time.finish("请输入程序。使用-help mbf查看语言解释。")
    code, _, stdin = text.replace("\r", "").partition("\n")
    await qq_time.send(await time_code(code, stdin))
qq_sub = qq_command("mbf.sub", args="子程序名 [内容] [-d 描述]", des="存入mbf子程序",
    doc="存入mbf子程序。内容含有空格、引号或反斜杠时请用单引号包裹。\n可用选项：\n    -d, --description：存入描述字符串。")
@qq_sub.handle()
async def qq_sub_handle(text: str = Depends(get_text), user: User = Depends(getUser)):
    try:
        opts, args = getopt.gnu_getopt(shlex.split(text), "d:", ["description="])
    except (getopt.GetoptError, ValueError) as e: # ValueError: 引号不成对
        await qq_sub.finish(f"参数错误！{e}")
    if not 1 <= len(args) <= 2:
        await qq_sub.finish("参数错误！使用-help mbf.sub查看用法。")
    description = next((value for _, value in opts), None)
    await qq_sub.send(save_sub(user, args[0], args[1] if len(args) == 2 else None, description))
qq_check = qq_command("mbf.check", args="子程序名", des="查看mbf子程序内容")
@qq_check.handle()
async def qq_check_handle(text: str = Depends(get_text)):
    await qq_check.send(check_sub(text))
qq_ls = qq_command("mbf.ls", des="列出所有mbf子程序")
@qq_ls.handle()
async def qq_ls_handle():
    await qq_ls.send(list_subs())
