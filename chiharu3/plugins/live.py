import asyncio, requests, json, re, os, traceback
from typing import Any
from nonebot import require
from nonebot.adapters import Bot, Message
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.adapters.discord.api import IntegerOption, SubCommandOption
from nonebot.log import logger
from nonebot.matcher import Matcher
from nonebot.params import CommandArg, Depends
from .helper.helper import rel, getGroup, Group
from .helper.platform import find_bot, qq_command, send_to

require("nonebot_plugin_apscheduler")

from nonebot_plugin_apscheduler import scheduler

matcher = on_slash_command(
    name="live_monitor",
    description="直播监控",
    options=[
        SubCommandOption(
        name="add",
        description="添加直播间监控",
        options=[
             IntegerOption(
                name="room_id",
                description="直播间ID",
                required=True
            )
        ]
    ),
    SubCommandOption(
        name="list",
        description="列出正在监控的直播间"
    ),
    SubCommandOption(
        name="remove",
        description="移除直播间监控",
        options=[
             IntegerOption(
                name="room_id",
                description="直播间ID",
                required=True
            )
        ]
     )
    ]
)

def load() -> dict[str, dict[str, Any]]:
    "{发送位置的 key: {直播间号: {streaming: bool}}}"
    if not os.path.exists(rel("live.json")):
        return {}
    with open(rel("live.json"), 'r') as f:
        return json.load(f)
def save(live_status: dict[str, dict[str, Any]]):
    with open(rel("live.json"), 'w') as f:
        json.dump(live_status, f)

def search_ret(ret):
    match = re.search(r'\{.*\}', ret)
    return "{}" if not match else match.group(0)

async def get_live_status(room_id: int) -> dict[str, Any] | None:
    loop = asyncio.get_event_loop()
    headers = {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36',
    }
    url = await loop.run_in_executor(None, lambda url: requests.get(url, headers=headers, timeout=20), f'https://api.live.bilibili.com/xlive/web-room/v1/index/getRoomPlayInfo?room_id={room_id}')
    response = json.loads(search_ret(url.text))
    if response['data']['live_status'] == 1:
        return {}
    return None

@scheduler.scheduled_job("interval", seconds=60, id="live_monitor", max_instances=1, coalesce=True)
async def monitor_live_status():
    updated: list[tuple[Bot, Group, str]] = []
    result: dict[tuple[str, str], bool] = {}
    for key, rooms in load().items():
        # 所在平台没有连上时先不查，免得漏掉开播提醒
        if (bot := find_bot(group := Group.from_key(key))) is None:
            continue
        for room_id, room in rooms.items():
            try:
                is_live = await get_live_status(int(room_id)) is not None
            except Exception as e:
                logger.error(f"Error while checking live status: {e.__class__.__name__} {e.args} {traceback.format_exc()}")
                continue
            result[key, room_id] = is_live
            if is_live and not room["streaming"]:
                updated.append((bot, group, room_id))
    # 查询期间列表可能被指令改过，重新读一遍再写
    live_status = load()
    for (key, room_id), is_live in result.items():
        if room_id in live_status.get(key, {}):
            live_status[key][room_id]["streaming"] = is_live
    if result:
        save(live_status)
    for bot, group, room_id in updated:
        try:
            await send_to(bot, group, f"Room https://live.bilibili.com/{room_id} is now live!")
        except Exception as e:
            logger.error(f"Error while sending live message to {group}: {e}")

async def add_room(group: Group, room_id: int) -> str:
    status = await get_live_status(room_id)
    live_status = load()
    live_status.setdefault(group.key, {})[str(room_id)] = {"streaming": status is not None}
    save(live_status)
    this_live_status = "Live" if status is not None else "Offline"
    return f"Room https://live.bilibili.com/{room_id} is now being monitored!\nCurrent status: {this_live_status}"
async def list_rooms(group: Group) -> str:
    rooms = load().get(group.key)
    if not rooms:
        return "No rooms are being monitored."
    response = "Currently monitored rooms:"
    for room_id in rooms:
        status = await get_live_status(int(room_id))
        this_live_status = "Live" if status is not None else "Offline"
        response += f"\n- Room https://live.bilibili.com/{room_id} {this_live_status}"
    return response
async def remove_room(group: Group, room_id: int) -> str:
    live_status = load()
    if str(room_id) not in live_status.get(group.key, {}):
        return f"Room https://live.bilibili.com/{room_id} was not being monitored."
    del live_status[group.key][str(room_id)]
    save(live_status)
    return f"Room https://live.bilibili.com/{room_id} is no longer being monitored."

@matcher.handle_sub_command("add")
async def handle_add_live_monitor(room_id: CommandOption[int], group: Group = Depends(getGroup)):
    await matcher.send_response(await add_room(group, room_id))
@matcher.handle_sub_command("list")
async def handle_list_live_monitor(group: Group = Depends(getGroup)):
    await matcher.send_response(await list_rooms(group))
@matcher.handle_sub_command("remove")
async def handle_remove_live_monitor(room_id: CommandOption[int], group: Group = Depends(getGroup)):
    await matcher.send_response(await remove_room(group, room_id))

qq_add = qq_command("live_monitor.add", args="直播间ID", des="添加直播间监控，开播时在本群提醒")
qq_list = qq_command("live_monitor.list", des="列出正在监控的直播间")
qq_remove = qq_command("live_monitor.remove", args="直播间ID", des="移除直播间监控")

async def get_room_id(matcher: Matcher, message: Message = CommandArg()) -> int:
    text = message.extract_plain_text().strip()
    if not text.isdecimal():
        await matcher.finish("请输入直播间ID。")
    return int(text)
@qq_add.handle()
async def qq_add_live_monitor(room_id: int = Depends(get_room_id), group: Group = Depends(getGroup)):
    await qq_add.send(await add_room(group, room_id))
@qq_list.handle()
async def qq_list_live_monitor(group: Group = Depends(getGroup)):
    await qq_list.send(await list_rooms(group))
@qq_remove.handle()
async def qq_remove_live_monitor(room_id: int = Depends(get_room_id), group: Group = Depends(getGroup)):
    await qq_remove.send(await remove_room(group, room_id))
