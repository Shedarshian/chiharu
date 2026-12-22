import datetime, traceback
from nonebot import get_driver
from nonebot.log import logger
from nonebot.message import run_postprocessor
from nonebot.matcher import Matcher
from nonebot.adapters import Bot, Event
from nonebot.adapters.discord import Bot as DiscordBot
from nonebot.adapters.discord import InteractionCreateEvent, MessageEvent, MessageSegment
from nonebot.adapters.onebot.v11 import MessageEvent as QQMessageEvent
from .helper.helper import DiscordGroup, getGroup, getUser, rel
from .helper.platform import find_bot

# 接收报错的 Discord 频道，QQ 上的报错也发到这里
ERROR_CHANNEL = DiscordGroup(int(getattr(get_driver().config, "error_channel", None) or 1237726203029225484))
MAX_LENGTH = 1500 # Discord 单条消息上限是2000字

@run_postprocessor
async def _(bot: Bot, event: Event, matcher: Matcher, e: Exception):
    err = ''.join(traceback.format_exception(e))
    with open(rel("error.txt"), 'a', encoding='utf-8') as f:
        f.write(datetime.datetime.now().isoformat() + '\n' + err + "\n\n")
    if (ind := err.find("await self.simple_run")) != -1:
        err = err[ind - 4:]
    if len(err) > MAX_LENGTH:
        err = "...\n" + err[-MAX_LENGTH:]
    if isinstance(event, (InteractionCreateEvent, MessageEvent)):
        channel = MessageSegment.mention_channel(event.channel_id) if event.channel_id else "<no id>"
        user = MessageSegment.mention_user((await getUser(event, matcher)).user_id)
        where = " in channel: " + channel + " by user " + user
    elif isinstance(event, QQMessageEvent):
        where = f" in {await getGroup(event, matcher)} by user {await getUser(event, matcher)}"
        try:
            await bot.send(event, f"出现了异常：{type(e).__name__}")
        except Exception as send_error:
            logger.warning(f"报错消息发送失败：{send_error}")
    else:
        where = ""
    if (discord := find_bot(ERROR_CHANNEL)) is not None:
        assert isinstance(discord, DiscordBot)
        await discord.send_to(ERROR_CHANNEL.channel_id, "An Error occured" + where + ".\n The stack trace is:\n```\n" + err + "```")
