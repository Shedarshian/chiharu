"""QQ 群消息上的按钮：机器人给自己的消息贴上表情回应，点一下等于发送对应的文字。

只有 QQ 群有表情回应。在 Discord 和 QQ 私聊里，这里的函数只会照常发送文字。
按钮只是快捷方式，每个按钮都必须有对应的文字指令，这样贴表情失败时也不影响使用。

    await send_with_buttons(bot, group, matcher.send, "使用还是不用？",
        [Button(YES, "使用", who), Button(NO, "不用", who)], valid)
"""
import asyncio, time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from nonebot import on_notice
from nonebot.adapters import Bot, Message
from nonebot.adapters.onebot.v11 import Bot as QQBot
from nonebot.adapters.onebot.v11 import GroupMessageEvent, NoticeEvent
from nonebot.adapters.onebot.v11 import Message as QQMessage
from nonebot.adapters.onebot.v11 import MessageSegment as QQSegment
from nonebot.exception import ActionFailed, NetworkError
from nonebot.log import logger

from .helper import Group, QQGroup, QQUser
from .platform import is_superuser

# 都在 QQ 官方的表情列表里。列表里没有箭头、数字和字母：
# https://bot.q.qq.com/wiki/develop/api-v2/openapi/emoji/model.html
JOIN = "👍"
START = "🎉"
YES = "👌"
NO = "❌"
FIRST = "☀"
SECOND = "☕"
ITEMS = "🍎🍓🍉🍞🍜"

INTERVAL = 0.3 # 连续贴表情的间隔秒数

def emoji_id(emoji: str) -> str:
    "QQ 用 Unicode 码位作为 emoji 的编号"
    return str(ord(emoji[0]))

Who = Callable[[QQUser, bool], bool]

@dataclass
class Button:
    emoji: str
    label: str # 显示在消息里的说明，为空则不显示
    who: Who # (点击的人, 是否为群管理员) -> 能不能点。不能点的人点了没有反应
    # 点击后当作这个人发送的文字，也可以是现算的，算出 None 表示这次点击无效
    text: str | Callable[[], str | None] | None = None
    on_remove: Callable[[QQUser], Awaitable[Any]] | None = None # 取消回应时执行，不检查 who
    once: bool = True # 点过一次后，整条消息的按钮都失效
    def __post_init__(self):
        if self.text is None:
            self.text = self.label

@dataclass
class Choice(Button):
    "可以多选的按钮，点了只是选中，取消回应就是取消选择"
    text: str | Callable[[], str | None] | None = ""
    chosen: bool = False

@dataclass
class Panel:
    "一条消息上的全部按钮"
    bot: Bot
    group: QQGroup
    message_id: int
    valid: Callable[[], bool] # 返回 False 后按钮不再起作用
    buttons: dict[str, Button] = field(default_factory=dict) # 表情编号: 按钮
    lock: asyncio.Lock = field(default_factory=asyncio.Lock) # 贴表情要按顺序来
    closed: bool = False
    @property
    def alive(self) -> bool:
        return not self.closed and self.valid()
    async def react(self, emoji: str, is_set: bool = True) -> bool:
        try:
            await self.bot.call_api("set_msg_emoji_like", message_id=self.message_id,
                emoji_id=emoji, set=is_set)
            return True
        except (ActionFailed, NetworkError) as e:
            logger.warning(f"表情回应 {emoji} 失败：{e!r}")
            return False
    async def set_buttons(self, buttons: list[Button]):
        "把按钮换成 buttons，已经贴上的不重复贴"
        old, self.buttons = self.buttons, {emoji_id(b.emoji): b for b in buttons}
        async with self.lock:
            for i, (emoji, is_set) in enumerate([(e, False) for e in old if e not in self.buttons] +
                    [(e, True) for e in self.buttons if e not in old]):
                if not self.alive:
                    return
                if i != 0:
                    await asyncio.sleep(INTERVAL)
                await self.react(emoji, is_set)

panels: dict[int, Panel] = {} # 消息编号: 按钮
_tasks: set[asyncio.Task] = set()

def run_later(coro) -> None:
    "不等贴完表情就继续后面的流程"
    task = asyncio.create_task(coro)
    _tasks.add(task) # 事件循环只保留弱引用
    task.add_done_callback(_tasks.discard)

def legend(buttons: list[Button]) -> str:
    return "　".join(f"{b.emoji}{b.label}" for b in buttons if b.label)

def attach(bot: Bot, group: Group, sent: Any, buttons: list[Button], valid: Callable[[], bool]) -> Panel | None:
    "给已经发出的消息加上按钮。sent: 发送消息的返回值"
    if not isinstance(group, QQGroup) or not isinstance(sent, dict) or not sent.get("message_id"):
        return None
    for message_id in [i for i, panel in panels.items() if not panel.alive]:
        del panels[message_id]
    panel = panels[sent["message_id"]] = Panel(bot, group, sent["message_id"], valid)
    run_later(panel.set_buttons(buttons))
    return panel

async def send_with_buttons(bot: Bot, group: Group, send: Callable[[Any], Awaitable[Any]], text: str | Message,
        buttons: list[Button], valid: Callable[[], bool], hint: str | None = None) -> Panel | None:
    """发送文字并加上按钮。hint: 代替自动生成的按钮说明。
    发送需要时间，valid 要在发送之前就准备好，不能在里面现取发送后的状态。"""
    if not isinstance(group, QQGroup) or not buttons:
        await send(text)
        return None
    sent = await send(text + "\n" + (legend(buttons) if hint is None else hint))
    return attach(bot, group, sent, buttons, valid)

async def get_member(bot: Bot, group: QQGroup, user_id: int) -> dict[str, Any]:
    "回应的通知里没有昵称和身份，需要另外查询"
    try:
        info = await bot.call_api("get_group_member_info", group_id=group.group_id, user_id=user_id)
    except (ActionFailed, NetworkError) as e:
        logger.warning(f"查询群成员失败：{e!r}")
        info = None
    return {"nickname": str(user_id), "card": "", "role": "member", **(info or {}), "user_id": user_id}

async def say(bot: QQBot, group: QQGroup, message_id: int, sender: dict[str, Any], text: str):
    "当作 sender 在群里发送了 text"
    await bot.handle_event(GroupMessageEvent(
        time=int(time.time()), self_id=int(bot.self_id), post_type="message", message_type="group",
        sub_type="normal", group_id=group.group_id, user_id=sender["user_id"], message_id=message_id,
        message=QQMessage(QQSegment.text(text)), raw_message=text, font=0,
        sender={k: sender[k] for k in ("user_id", "nickname", "card", "role")})) # type: ignore

# 收到的点击：(通知, 表情编号, 是否为添加)。-test.reaction 用来检查点击有没有送到
listeners: list[Callable[[NoticeEvent, str, bool], Awaitable[Any]]] = []

async def is_reaction(event: NoticeEvent) -> bool:
    return event.notice_type == "group_msg_emoji_like" and getattr(event, "user_id", None) != event.self_id
reaction = on_notice(rule=is_reaction)

@reaction.handle()
async def handle_reaction(bot: QQBot, event: NoticeEvent):
    added: bool = event.sub_type == "add" # type: ignore
    for like in event.likes: # type: ignore
        emoji = str(like["emoji_id"])
        for listener in list(listeners):
            await listener(event, emoji, added)
        await press(bot, event.message_id, event.user_id, emoji, added) # type: ignore

async def press(bot: QQBot, message_id: int, user_id: int, emoji: str, added: bool):
    panel = panels.get(message_id)
    if panel is None or not panel.alive or (button := panel.buttons.get(emoji)) is None:
        return
    if isinstance(button, Choice):
        if button.who(QQUser(user_id, ""), False):
            button.chosen = added
        return
    if not added and button.on_remove is None:
        return
    sender = await get_member(bot, panel.group, user_id)
    user = QQUser(user_id, sender["card"] or sender["nickname"])
    # 查询期间对局可能已经变了，或者被别人抢先点了
    if not panel.alive:
        return
    if not added:
        await button.on_remove(user) # type: ignore
        return
    if not button.who(user, sender["role"] in ("admin", "owner") or is_superuser(user)):
        return
    text = button.text() if callable(button.text) else button.text
    if text is None:
        return
    if button.once:
        panel.closed = True
    await say(bot, panel.group, message_id, sender, text)
