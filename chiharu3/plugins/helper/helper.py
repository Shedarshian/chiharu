import contextlib
from abc import ABC, abstractmethod
from dataclasses import field
from os import makedirs, path
from nonebot import get_driver
from nonebot.adapters import Event
from nonebot.adapters.discord import InteractionCreateEvent, MessageEvent, DirectMessageCreateEvent
from nonebot.adapters.discord.commands.matcher import ApplicationCommandMatcher
from nonebot.adapters.onebot.v11 import GroupMessageEvent, PrivateMessageEvent
from nonebot.adapters.onebot.v11 import MessageEvent as QQMessageEvent
from nonebot.matcher import Matcher
from pydantic.dataclasses import dataclass

ROOT = path.dirname(path.dirname(path.dirname(path.abspath(__file__))))
# 数据目录默认是 chiharu3/data，可在 .env 里用 CHIHARU_DATA 改到别处
PATH = getattr(get_driver().config, "chiharu_data", None) or path.join(ROOT, "data")
PATH_IMG = path.join(PATH, "images")
PATH_REC = path.join(PATH, "record")
PATH_PAGE = path.join(PATH, "page")

def _join(base: str, rel_path: str):
    full = path.join(base, rel_path)
    makedirs(path.dirname(full), exist_ok=True)
    return full
def rel(rel_path: str):
    return _join(PATH, rel_path)
def img(rel_path: str):
    return _join(PATH_IMG, rel_path)
def rec(rel_path: str):
    return _join(PATH_REC, rel_path)
def pag(rel_path: str):
    return _join(PATH_PAGE, rel_path)

@contextlib.asynccontextmanager
async def Waiting(matcher: type[ApplicationCommandMatcher]):
    try:
        await matcher.send_deferred_response()
        yield
    except Exception:
        await matcher.edit_response("出现了异常，没有返回！")
        raise

@dataclass(frozen=True)
class Group(ABC):
    """一个可以发消息的地方：Discord 频道、QQ 群或 QQ 私聊。"""
    @property
    @abstractmethod
    def id(self) -> int: ...
    @property
    @abstractmethod
    def key(self) -> str:
        """存进 json 时用的键，可用 Group.from_key 还原。"""
    @staticmethod
    def from_key(key: str) -> 'Group':
        kind, _, num = key.rpartition(":")
        return {"": DiscordGroup, "qq": QQGroup, "qq-private": QQPrivate}[kind](int(num))
@dataclass(frozen=True)
class QQGroup(Group):
    group_id: int
    @property
    def id(self):
        return self.group_id
    @property
    def key(self):
        return f"qq:{self.group_id}"
    def __str__(self):
        return f"qq:{self.group_id}"
@dataclass(frozen=True)
class QQPrivate(Group):
    user_id: int
    @property
    def id(self):
        return self.user_id
    @property
    def key(self):
        return f"qq-private:{self.user_id}"
    def __str__(self):
        return f"qq-private:{self.user_id}"
@dataclass(frozen=True)
class DiscordGroup(Group):
    channel_id: int
    @property
    def id(self):
        return self.channel_id
    @property
    def key(self):
        return str(self.channel_id)
    def __str__(self):
        return f"discord:{self.channel_id}"

# 名字不参与比较：群名片和用户名在对局中途可能会改
@dataclass(frozen=True)
class User:
    user_id: int
    name: str = field(compare=False)
@dataclass(frozen=True)
class QQUser(User):
    def __str__(self):
        return f"qq:{self.user_id}, name={self.name}"
@dataclass(frozen=True)
class DiscordUser(User):
    def __str__(self):
        return f"discord:{self.user_id}, name={self.name}"

async def getGroup(event: Event, matcher: Matcher):
    if isinstance(event, (InteractionCreateEvent, MessageEvent)) and (channel_id := event.channel_id):
        return DiscordGroup(channel_id)
    if isinstance(event, GroupMessageEvent):
        return QQGroup(event.group_id)
    if isinstance(event, PrivateMessageEvent):
        return QQPrivate(event.user_id)
    matcher.skip()
async def getUser(event: Event, matcher: Matcher):
    if isinstance(event, InteractionCreateEvent):
        if event.member and event.member.user:
            return DiscordUser(event.member.user.id, event.member.user.username)
        if event.user:
            return DiscordUser(event.user.id, event.user.username)
    if isinstance(event, MessageEvent):
        return DiscordUser(event.author.id, event.author.username)
    if isinstance(event, QQMessageEvent):
        name = event.sender.card or event.sender.nickname or str(event.user_id)
        return QQUser(event.user_id, name)
    matcher.skip()

def isDM(event: Event) -> bool | None:
    """不知道是不是私聊时返回 None。"""
    if isinstance(event, InteractionCreateEvent):
        from nonebot.adapters.discord.api.types import ChannelType
        if not event.channel:
            return None
        return event.channel.type in (ChannelType.DM, ChannelType.GROUP_DM)
    return isinstance(event, (DirectMessageCreateEvent, PrivateMessageEvent))
async def requireNoDM(event: Event, matcher: Matcher):
    if isinstance(event, InteractionCreateEvent) and event.channel:
        from nonebot.adapters.discord.api.types import ChannelType
        if event.channel.type != ChannelType.GUILD_TEXT:
            await matcher.send("本指令不允许DM。")
            matcher.skip()
    if isinstance(event, DirectMessageCreateEvent):
        await matcher.send("本指令不允许DM。")
        matcher.skip()
    if isinstance(event, PrivateMessageEvent):
        await matcher.send("请在群里玩")
        matcher.skip()
async def requireDM(event: Event, matcher: Matcher):
    if isDM(event) is False:
        await matcher.send("请私聊使用本指令。" if isinstance(event, GroupMessageEvent) else "本指令只允许DM。")
        matcher.skip()
