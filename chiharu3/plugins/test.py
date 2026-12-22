import asyncio, sys, contextlib, os, subprocess
from io import StringIO
from .helper.helper import rel, getGroup, getUser, Group, User
from .helper.platform import find_bot, qq_command, send_to
from nonebot import get_driver, on_command
from nonebot.adapters import Bot, Event, Message
from nonebot.permission import SUPERUSER
from nonebot.params import CommandArg, Depends
from nonebot.adapters.discord.api import StringOption
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.matcher import Matcher

matcher = on_slash_command(
    name="test",
    description="测试用指令",
    options=[StringOption(
        name="option",
        description="测试"
    )]
)
qq_test = qq_command("test", hide=True)

def test_option(option: str | None, group: Group, user: User) -> str:
    if option == "check":
        return f"channel id: {group.id}\n user id: {user.user_id}"
    return "unknown option!"

@matcher.handle()
async def test(option: CommandOption[str | None], group: Group = Depends(getGroup), user: User = Depends(getUser)):
    await matcher.send_response(test_option(option, group, user))
@qq_test.handle()
async def qq_test_handle(msg: Message = CommandArg(), group: Group = Depends(getGroup), user: User = Depends(getUser)):
    await qq_test.send(test_option(msg.extract_plain_text().strip(), group, user))

# 仅 .env 里 SUPERUSERS 列出的账号可用，两个平台通用
matcher_exec = on_command(('python', 'exec'), permission=SUPERUSER)
matcher_await = on_command(('python', 'await'), permission=SUPERUSER)
matcher_pull = on_command(('python', 'pull'), permission=SUPERUSER)
matcher_shutdown = on_command(('python', 'shutdown'), permission=SUPERUSER)

@contextlib.contextmanager
def stdoutIO(stdout=None):
    old = sys.stdout
    if stdout is None:
        stdout = StringIO()
    sys.stdout = stdout
    try:
        yield stdout
    finally:
        sys.stdout = old

@matcher_exec.handle()
async def python_exec(bot: Bot, event: Event, matcher: Matcher, msg: Message = CommandArg()):
    with stdoutIO() as s:
        exec(msg.extract_plain_text())
    await matcher_exec.send(s.getvalue()[:-1] or "（没有输出）")

@matcher_await.handle()
async def PythonAwait(bot: Bot, event: Event, matcher: Matcher, msg: Message = CommandArg()):
    scope: dict = {}
    with stdoutIO() as s:
        exec('async def main(bot, event, matcher):\n  ' + '\n  '.join(msg.extract_plain_text().split('\n')), globals(), scope)
        await scope['main'](bot, event, matcher)
    if s.getvalue():
        await matcher_await.send(s.getvalue()[:-1])

@matcher_pull.handle()
async def PythonPull():
    result = await asyncio.to_thread(subprocess.run, ["git", "pull"], capture_output=True)
    await matcher_pull.send((result.stdout + result.stderr).decode('utf-8', 'replace').strip())

@matcher_shutdown.handle()
async def PythonRestart(group: Group = Depends(getGroup)):
    # start.py 看到退出码 2 会重新启动机器人
    with open(rel("restart.txt"), 'w') as f:
        f.write(group.key)
    sys.exit(2)

@get_driver().on_bot_connect
async def ready(bot: Bot):
    if not os.path.exists(rel("restart.txt")):
        return
    with open(rel("restart.txt"), 'r') as f:
        group = Group.from_key(f.readline().strip())
    if find_bot(group) is not bot:
        return
    os.remove(rel("restart.txt"))
    await send_to(bot, group, "restarted!")
