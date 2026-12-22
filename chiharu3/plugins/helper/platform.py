"""Discord 与 QQ 的差异都收在这里，其余代码只用这些函数收发消息。

QQ 的指令规则沿用 chiharu1：以 - 开头、用 . 分割，不需要 at。
"""
from io import BytesIO
from nonebot import get_bots, get_driver, on_command
from nonebot.adapters import Bot, Event, Message, MessageSegment
from nonebot.adapters.discord import Bot as DiscordBot
from nonebot.adapters.discord import MessageSegment as DiscordSegment
from nonebot.adapters.discord.api import File
from nonebot.adapters.onebot.v11 import Bot as QQBot
from nonebot.adapters.onebot.v11 import GroupMessageEvent
from nonebot.adapters.onebot.v11 import Message as QQMessage
from nonebot.adapters.onebot.v11 import MessageEvent as QQMessageEvent
from nonebot.adapters.onebot.v11 import MessageSegment as QQSegment
from nonebot.internal.matcher import current_bot
from nonebot.matcher import Matcher
from nonebot.params import Command, CommandStart
from PIL import Image

from .helper import Group, DiscordGroup, QQGroup, QQPrivate, User, DiscordUser, QQUser

COMMAND_START = "-"
# 指令名: (参数, 一行说明, 详细说明)，按注册顺序排列
qq_help: dict[str, tuple[str, str, str]] = {}

async def is_qq_command(event: Event, start: str | None = CommandStart()) -> bool:
    return isinstance(event, QQMessageEvent) and start == COMMAND_START
async def not_command(cmd: tuple[str, ...] | None = Command()) -> bool:
    return cmd is None

def qq_command(name: str, *aliases: str, args: str = "", des: str = "", doc: str = "",
               hide: bool = False) -> type[Matcher]:
    """注册一条只在 QQ 上生效的指令，name 形如 "play.xiangqi.begin"。"""
    if not hide:
        qq_help[name] = (args, des, doc)
    return on_command(tuple(name.split(".")), rule=is_qq_command,
                      aliases={tuple(alias.split(".")) for alias in aliases},
                      force_whitespace=True, _depth=1)

def mention(user: User) -> MessageSegment:
    if isinstance(user, QQUser):
        return QQSegment.at(user.user_id)
    return DiscordSegment.mention_user(user.user_id)

def image(content: Image.Image | bytes, name: str = "image.png") -> MessageSegment:
    """按当前事件所在的平台生成图片消息。"""
    if isinstance(content, Image.Image):
        buffer = BytesIO()
        content.save(buffer, "PNG")
        content = buffer.getvalue()
    if isinstance(current_bot.get(), QQBot):
        return QQSegment.image(content)
    return DiscordSegment.attachment(File(filename=name, content=content))

def find_bot(target: Group | User) -> Bot | None:
    """目标所在平台上在线的机器人账号。"""
    cls = QQBot if isinstance(target, (QQGroup, QQPrivate, QQUser)) else DiscordBot
    return next((bot for bot in get_bots().values() if isinstance(bot, cls)), None)

def _qq_message(message: str | Message | MessageSegment) -> Message:
    # 直接传字符串会被当成 CQ 码解析
    return QQMessage(QQSegment.text(message) if isinstance(message, str) else message)

async def send_to(bot: Bot, group: Group, message: str | Message | MessageSegment):
    if isinstance(group, DiscordGroup):
        return await bot.send_to(group.channel_id, message)
    if isinstance(group, QQGroup):
        return await bot.send_group_msg(group_id=group.group_id, message=_qq_message(message))
    assert isinstance(group, QQPrivate)
    return await bot.send_private_msg(user_id=group.user_id, message=_qq_message(message))

async def send_private(bot: Bot, user: User, message: str | Message | MessageSegment,
                       group: Group | None = None):
    if isinstance(user, DiscordUser):
        channel = await bot.create_DM(recipient_id=user.user_id)
        return await bot.send_to(channel.id, message)
    # 带上群号后，不是好友也能走群临时会话
    params = {"group_id": group.group_id} if isinstance(group, QQGroup) else {}
    return await bot.send_private_msg(user_id=user.user_id, message=_qq_message(message), **params)

def is_superuser(user: User) -> bool:
    prefix = "onebot" if isinstance(user, QQUser) else "discord"
    superusers = get_driver().config.superusers
    return str(user.user_id) in superusers or f"{prefix}:{user.user_id}" in superusers

def is_group_admin(event: Event) -> bool:
    return isinstance(event, GroupMessageEvent) and event.sender.role in ("admin", "owner")
