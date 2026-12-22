"""QQ 聊天室：机器人把一个人私聊发来的话转发给房间里的其他人。麻将开房间时会自动建一个。"""
import asyncio
from collections.abc import Awaitable
from dataclasses import dataclass, field
from nonebot import on_message
from nonebot.adapters.onebot.v11 import ActionFailed, Message, MessageSegment, PrivateMessageEvent
from nonebot.log import logger
from nonebot.params import Depends
from .helper.helper import QQUser, getUser, requireDM
from .helper.platform import find_bot, not_command, qq_command
from .tools import get_text

@dataclass
class ChatRoom:
    id: int
    name: str
    members: list[QQUser] = field(default_factory=list)
    auto: bool = False # 游戏自动建的，跟着游戏一起关闭

rooms: dict[int, ChatRoom] = {}
joined: dict[QQUser, ChatRoom] = {}

def open_room(name: str, auto: bool = False) -> ChatRoom:
    id = next(i for i in range(1, len(rooms) + 2) if i not in rooms)
    rooms[id] = ChatRoom(id, name, auto=auto)
    return rooms[id]
def enter(room: ChatRoom, user: QQUser):
    "一个人同时只能在一个聊天室里，会先离开原来的"
    leave(user)
    room.members.append(user)
    joined[user] = room
def leave(user: QQUser) -> ChatRoom | None:
    room = joined.pop(user, None)
    if room:
        room.members.remove(user)
        if not room.members and not room.auto:
            rooms.pop(room.id, None)
    return room
def close(room: ChatRoom):
    for user in list(room.members):
        leave(user)
    rooms.pop(room.id, None)

async def deliver(user: QQUser, message: Message):
    if (bot := find_bot(user)) is None:
        return
    try:
        await bot.send_private_msg(user_id=user.user_id, message=message)
    except ActionFailed as e:
        logger.warning(f"聊天室转发给 {user.user_id} 失败：{e!r}")
async def tell(room: ChatRoom, message: Message, but: QQUser | None = None):
    tasks: list[Awaitable] = [deliver(user, message) for user in room.members if user != but]
    await asyncio.gather(*tasks)
async def say(room: ChatRoom, user: QQUser, message: Message):
    "转发 user 说的话。文字、图片和表情以外的内容转发不了，换成文字说明"
    out = Message(MessageSegment.text(f"{user.name}："))
    for segment in message:
        if segment.type in ("text", "face"):
            out += segment
        elif segment.type == "image" and (url := segment.data.get("url") or segment.data.get("file")):
            out += MessageSegment.image(url)
        else:
            out += MessageSegment.text(f"[{segment.type}]")
    await tell(room, out, user)

def describe(room: ChatRoom) -> str:
    return f"{room.id}号聊天室「{room.name}」：{'、'.join(u.name for u in room.members)}"

private = [Depends(requireDM)]
room_new = qq_command("room.new", args="[名字]", des="创建聊天室，机器人会把你私聊发的话转发给其他人",
    doc="创建一个聊天室并进入。之后你私聊机器人说的话会转发给房间里的所有人，别人说的也会转发给你。\n"
        "以 - 开头的指令不会被转发。一个人同时只能在一个聊天室里。\n例：-room.new 周末麻将")
@room_new.handle(parameterless=private)
async def on_new(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    room = open_room(text.strip()[:20] or f"{user.name}的聊天室")
    enter(room, user)
    await room_new.finish(f"已创建并进入{room.id}号聊天室「{room.name}」。其他人私聊我 -room.join {room.id} 加入，-room.leave 离开。")

room_join = qq_command("room.join", args="房间号", des="进入聊天室", doc="例：-room.join 1。房间号用-room.list查看。")
@room_join.handle(parameterless=private)
async def on_join(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    room = rooms.get(int(text)) if text.strip().isdecimal() else None
    if room is None:
        await room_join.finish("没有这个聊天室，使用-room.list查看。")
    if joined.get(user) is room:
        await room_join.finish("你已经在这个聊天室里了。")
    enter(room, user)
    await tell(room, Message(MessageSegment.text(f"{user.name} 进入了聊天室。")), user)
    await room_join.finish("已进入" + describe(room))

room_leave = qq_command("room.leave", des="离开聊天室", doc="离开现在的聊天室，之后私聊说的话不再转发。最后一个人离开时聊天室关闭。")
@room_leave.handle(parameterless=private)
async def on_leave(user: QQUser = Depends(getUser)):
    room = leave(user)
    if room is None:
        await room_leave.finish("你不在聊天室里。")
    await tell(room, Message(MessageSegment.text(f"{user.name} 离开了聊天室。")))
    await room_leave.finish(f"已离开{room.id}号聊天室。")

room_list = qq_command("room.list", des="查看现有的聊天室")
@room_list.handle()
async def on_list():
    await room_list.finish("\n".join(describe(room) for room in rooms.values()) or "现在没有聊天室，使用-room.new创建。")

async def in_room(event: PrivateMessageEvent) -> bool:
    return any(user.user_id == event.user_id for user in joined)
# 排在麻将的 -1 后面，对局中的出牌不会被转发；排在 game.py 的 matcher_message（1）前面，因为它会拦下所有消息
chat = on_message(rule=in_room, priority=0, block=False)
@chat.handle()
async def on_chat(event: PrivateMessageEvent, user: QQUser = Depends(getUser), is_chat: bool = Depends(not_command)):
    if not is_chat or user not in joined:
        return
    message = event.message.copy()
    if message and message[0].type == "text" and message[0].data["text"][:1] in ("'", "’", "‘", "＇"):
        message[0] = MessageSegment.text(message[0].data["text"][1:]) # ' 开头表示这句一定是聊天
    await say(joined[user], user, message)
