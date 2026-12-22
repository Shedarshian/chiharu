import asyncio, sys, contextlib, os, subprocess, time
from io import StringIO
from .helper.buttons import FIRST, INTERVAL, ITEMS, JOIN, NO, SECOND, START, YES, Panel, emoji_id, listeners, panels
from .helper.helper import rel, getGroup, getUser, Group, QQGroup, User
from .helper.platform import find_bot, is_superuser, qq_command, send_to
from nonebot import get_bot, get_driver, on_command
from nonebot.adapters import Bot, Event, Message
from nonebot.adapters.onebot.v11 import NoticeEvent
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

# 检查 QQ 的表情回应能不能当按钮用，仅 SUPERUSERS 可用。测完可以删掉这一段
REACTION_MINUTES = 10
REACTION_USED = JOIN + START + YES + NO + FIRST + SECOND + ITEMS
REACTION_EXTRA = "⬆⬇⬅➡✅🔄↩🔴🔵🟢①②③" # 不在官方列表里，看能不能贴上
qq_reaction = qq_command("test.reaction", hide=True)
testing: dict[int, dict[int, str]] = {} # 群号: {消息编号: 说明}

async def report_reaction(event: NoticeEvent, emoji: str, added: bool):
    messages = testing.get(event.group_id) # type: ignore
    if messages is None or event.message_id in panels: # type: ignore
        return
    where = messages.get(event.message_id, f"未知消息（{event.message_id}）") # type: ignore
    shown = next((c for c in REACTION_USED + REACTION_EXTRA if emoji_id(c) == emoji), "其他表情")
    await send_to(get_bot(str(event.self_id)), QQGroup(event.group_id), # type: ignore
        f"收到：{event.user_id} {'点了' if added else '取消了'}{shown}（{emoji}），在{where}上。") # type: ignore
listeners.append(report_reaction)

@qq_reaction.handle()
async def qq_reaction_handle(bot: Bot, group: Group = Depends(getGroup), user: User = Depends(getUser)):
    if not is_superuser(user):
        return
    if not isinstance(group, QQGroup):
        await qq_reaction.finish("表情回应只能用于群消息，请在群里使用。")
    if group.group_id in testing:
        await qq_reaction.finish("正在测试中。")
    messages = testing[group.group_id] = {}
    asyncio.get_running_loop().call_later(REACTION_MINUTES * 60, testing.pop, group.group_id)
    result = []
    for name, emojis in (("第1条", REACTION_USED), ("第2条", REACTION_EXTRA)):
        sent = await qq_reaction.send(f"{name}测试消息，应当贴上：\n{' '.join(emojis)}")
        messages[sent["message_id"]] = name
        panel = Panel(bot, group, sent["message_id"], lambda: True)
        start = time.monotonic()
        failed = []
        for emoji in emojis:
            if not await panel.react(emoji_id(emoji)):
                failed.append(emoji)
            await asyncio.sleep(INTERVAL)
        result.append(f"{name}：贴了{len(emojis)}个，用时{time.monotonic() - start:.1f}秒，"
            + ("失败：" + " ".join(failed) if failed else "全部返回成功") + "。")
    await qq_reaction.send("\n".join(result) + "\n请核对两条消息上实际显示了哪些表情，"
        f"再各点一个、取消一个，最好换一个人也点一次。{REACTION_MINUTES}分钟内收到点击会在这里报告。")
