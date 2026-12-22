# mypy: disable-error-code="typeddict-item"
from typing import Dict, Any, Callable, Awaitable, Literal
from pydantic import ConfigDict
from pydantic.dataclasses import dataclass
from dataclasses import field
import re, random, more_itertools
from nonebot.typing import T_State
from nonebot.params import CommandArg, Depends, EventMessage
from nonebot.matcher import Matcher
from nonebot.adapters import Bot, Message, MessageSegment
from nonebot.adapters.discord import on_slash_command, CommandOption
from nonebot.adapters.discord import MessageSegment as DiscordSegment
from nonebot.exception import ActionFailed
from nonebot.adapters.discord.api import SubCommandOption, StringOption, SelectMenu, SelectOption, ComponentType
from nonebot.adapters.discord.event import MessageComponentInteractionEvent
from ..game import GameSameGroup, GameData, DeleteFunc
from ..helper.helper import getUser, getGroup, Group, User
from ..helper.buttons import FIRST, NO, SECOND, YES, Button, send_with_buttons
from ..helper.platform import qq_command, mention, image, send_private
from .cacason.ccs_helper import all_extensions
from .cacason.ccs_tile import readPackData
from .cacason.ccs_board import Board

version = (3, 1, 0)
changelog = """ver 3.0.0
· 迁移。
var 3.1.0
· 九扩与十扩完成。"""

@dataclass(config=ConfigDict(arbitrary_types_allowed=True))
class CacasonGameData(GameData):
    starting_tile: int = 0
    extensions: dict[int, str] = field(default_factory=dict)
    waiting_player_num: bool = False
    board: Board | None = None

cacason = GameSameGroup('cacason', "卡卡颂", (1, 6), CacasonGameData,
    qq_hint="\n使用-play.cacason.extension open修改扩展，如-play.cacason.extension open ex1。只有1人时开始为单人模拟。")

# 固定选项在 QQ 上的按钮：(表情, 说明)
OPTIONS = {"不放": (NO, "不放"), "不抓": (NO, "不抓"), "返回": (NO, "返回"),
    "使用": (YES, "使用"), "不用": (NO, "不用"),
    "添加": (YES, "添加"), "移除": (NO, "移除"),
    "扩张": (FIRST, "扩张"), "计分": (SECOND, "计分"),
    "1": (FIRST, "第1个分"), "2": (SECOND, "第2个分")}

def getSend(matcher: Matcher, bot: Bot, sender: User, group: Group, data: CacasonGameData):
    async def send(prompt: str | MessageSegment | list[MessageSegment], /, private: bool=False,
            user: list[User] | User | None=None, options: list[str]=[]):
        if isinstance(prompt, list):
            prompt = prompt[0]
        if private:
            try:
                await send_private(bot, sender, prompt, group)
            except ActionFailed:
                await matcher.send(mention(sender) + "私聊发送失败，请先允许机器人私聊你。")
            return
        users = [] if user is None else user if isinstance(user, list) else [user]
        for u in reversed(list(dict.fromkeys(users))):
            prompt = mention(u) + prompt
        board = data.board
        if not options or board is None:
            await matcher.send(prompt)
            return
        step = board.step
        def who(user: User, admin: bool) -> bool:
            return user == data.players[0 if len(data.players) == 1 else board.current_player_id]
        await send_with_buttons(bot, group, matcher.send, prompt,
            [Button(*OPTIONS[option], who, option) for option in options],
            lambda: cacason.center.get(group) is data and board.step == step)
    return send

def makeExtensions(to_add: list[tuple[int, str]]) -> tuple[dict[int, str], int]:
    """由(扩展编号, 小项字母)得到(扩展, 起始板块所在的扩展)。"""
    extensions: dict[int, str] = {}
    for i, letters in to_add:
        extensions[i] = ''.join(sorted(set(extensions.get(i, "") + letters)))
    # 目前Board只支持以河流(扩展7)起始，扩展6的卡卡颂城起始还没有做
    river = readPackData()["packs"][7]["has_begin"]
    return extensions, 7 if any(chr(ord('a') + c) in extensions.get(7, "") for c in river) else 0
def smallExtension(i: int, c: int) -> tuple[int, str]:
    return i, ''.join(chr(ord('a') + x) for x in readPackData()["packs"][i]["small"][c])
def randomExtensions(big: int, small: int):
    packs = readPackData()["packs"]
    bigs = [(pack["id"], all_extensions[pack["id"]]) for pack in packs if pack.get("big", False)]
    smalls = [smallExtension(pack["id"], c) for pack in packs for c in range(len(pack.get("small", [])))]
    return makeExtensions(random.sample(bigs, big) + random.sample(smalls, small))
def strExtensions(extensions: dict[int, str]) -> str:
    packs = readPackData()["packs"]
    return '\n* '.join(packName(packs[item]) + "\n  " + '，'.join(packs[item]["things"][ord(c) - ord('a')] for c in value)
        for item, value in extensions.items() if item != 0)

@cacason.begin_message()
async def ccs_choose_menu():
    from .cacason.ccs_tile import readPackData
    all_options: list[tuple[str, str]] = [("随机2大4小", "random1"), ("随机3大6小", "random2")]
    for pack in readPackData()["packs"]:
        if pack.get("big"):
            all_options.append((pack["full_name"], str(pack["id"])))
        elif pack.get("small"):
            for i, s in enumerate(pack.get("small_name")):
                all_options.append((pack["full_name"] + "：" + s, f"{pack['id']}_{i}"))
    menu = DiscordSegment.component(SelectMenu(type=ComponentType.StringSelect,
            custom_id="extension_menu",
            options=[SelectOption(label=name, value=i) for name, i in all_options],
            min_values=1,
            max_values=len(all_options)))
    return menu

@cacason.begin_message_handle()
async def ccs_choose(state: T_State, event: MessageComponentInteractionEvent,
            matcher: Matcher,
            user: User=Depends(getUser),
            group: Group=Depends(getGroup),
            data: CacasonGameData=Depends(cacason.get_event_data)):
    button = state["button_id"]
    if button == "extension_menu":
        if user not in cacason.uncomplete[group].players:
            await matcher.send(mention(user) + "不在对局中，无法修改扩展！")
            return
        if not event.data.values:
            return
        if (r2 := "random2" in event.data.values) or "random1" in event.data.values:
            ret = randomExtensions(3, 6) if r2 else randomExtensions(2, 4)
        else:
            ret = makeExtensions([smallExtension(*map(int, s.split('_'))) if "_" in s else (int(s), all_extensions[int(s)])
                for s in event.data.values])
        data.extensions, data.starting_tile = ret
        await matcher.send(mention(user) + "已开的扩展为：\n* " + strExtensions(data.extensions))

qq_extension = qq_command("play.cacason.extension", args="check | open 扩展 | close 扩展",
    des="修改卡卡颂对局使用的扩展",
    doc="""修改卡卡颂对局使用的扩展，需先使用-play.cacason.begin创建对局。查询扩展列表请使用-cacason.rule。
使用例：-play.cacason.extension check：查询目前开启了哪些扩展包。
-play.cacason.extension open ex1：开启所有扩展包1的内容。
-play.cacason.extension open ex1b：开启扩展包1，但只开启1中b小项的内容。
-play.cacason.extension close ex1a：关闭扩展包1中a小项的内容。
-play.cacason.extension open random1：随机开启2个大扩与4个小扩。
-play.cacason.extension open random2：随机开启3个大扩与6个小扩。""")

@qq_extension.handle()
async def ccs_extension(message: Message=CommandArg(),
            user: User=Depends(getUser),
            group: Group=Depends(getGroup)):
    data = cacason.uncomplete.get(group)
    if not isinstance(data, CacasonGameData):
        await qq_extension.finish("没有等待开始的对局，使用-play.cacason.begin创建。")
    do, *args = message.extract_plain_text().split() or ["check"]
    if do == "check" and not args:
        await qq_extension.finish("已开的扩展为：\n* " + strExtensions(data.extensions) if data.extensions else "目前没有开启扩展。")
    if do not in ("open", "close") or not args:
        await qq_extension.finish("参数错误！使用-help play.cacason.extension查看帮助。")
    if user not in data.players:
        await qq_extension.finish("您不在对局中，无法修改扩展！")
    if do == "open" and args in (["random1"], ["random2"]):
        ret = randomExtensions(3, 6) if args == ["random2"] else randomExtensions(2, 4)
    else:
        packs = readPackData()["packs"]
        changes: list[tuple[int, str]] = []
        for arg in args:
            match = re.fullmatch(r"ex(\d+)([a-z]*)", arg)
            if match is None or (i := int(match.group(1))) not in all_extensions:
                await qq_extension.finish(f"未找到扩展{arg}，请使用扩展编号如ex1或ex1ab。")
            done = ''.join(c for c in all_extensions[i] if ord(c) - ord('a') not in packs[i].get("undone", []))
            letters = match.group(2) or (done if do == "open" else all_extensions[i])
            if do == "open" and (wrong := set(letters) - set(done)):
                await qq_extension.finish(f"扩展ex{i}没有{'、'.join(sorted(wrong))}小项，或还没有做完。")
            changes.append((i, letters))
        if do == "open":
            ret = makeExtensions(list(data.extensions.items()) + changes)
        else:
            left = dict(data.extensions)
            for i, letters in changes:
                left[i] = ''.join(c for c in left.get(i, "") if c not in letters)
            ret = makeExtensions([(i, letters) for i, letters in left.items() if letters])
    data.extensions, data.starting_tile = ret
    await qq_extension.send("已开的扩展为：\n* " + strExtensions(data.extensions) if data.extensions else "目前没有开启扩展。")

@cacason.start()
async def ccs_start(matcher: Matcher, bot: Bot,
            data: CacasonGameData=Depends(cacason.get_event_data),
            delete_func: DeleteFunc=Depends(cacason.get_delete_func),
            user: User=Depends(getUser),
            group: Group=Depends(getGroup)):
    # data: {'players': [user], 'game': GameSameGroup instance, 'args': [args], 'anything': anything}
    if len(data.players) == 1:
        data.waiting_player_num = True
        await matcher.send("请输入你想模拟的玩家数")
    else:
        order = list(range(len(data.players)))
        random.shuffle(order)
        data.players = [data.players[i] for i in order]
        extensions: dict[int, str] = data.extensions
        extensions[0] = "a"
        board: Board = Board(extensions, data.players, data.starting_tile, group.id)
        data.board = board
        send = getSend(matcher, bot, user, group, data)
        await board.advance(send, delete_func)

@cacason.process()
async def ccs_process(matcher: Matcher, bot: Bot,
            data: CacasonGameData=Depends(cacason.get_event_data),
            delete_func: DeleteFunc=Depends(cacason.get_delete_func),
            message: Message=EventMessage(),
            user: User=Depends(getUser),
            group: Group=Depends(getGroup)):
    command = message.extract_plain_text().strip()
    send = getSend(matcher, bot, user, group, data)
    if data.waiting_player_num:
        if user in data.players and command in ("2", "3", "4", "5", "6"):
            # 开始游戏
            data.waiting_player_num = False
            extensions: dict[int, str] = data.extensions
            extensions[0] = "a"
            board: Board = Board(extensions, [data.players[0]] * int(command), data.starting_tile, group.id)
            data.board = board
            await board.advance(send, delete_func)
        return
    if data.board is None:
        return
    board = data.board

    if command.startswith("查询剩余"):
        await matcher.send(board.saveRemainTileImg())
        return
    if command == "重新查询":
        await matcher.send(board.saveImg())
        return
    if user not in data.players:
        return
    user_id: int = data.players.index(user)
    if command == "查询礼物":
        await send("你手中的礼物卡有：" + board.players[user_id].giftsText(), private=True)
        return
    if len(data.players) != 1 and data.players[board.current_player_id] != user:
        return
    if len(data.players) == 1:
        if command.startswith("修改起始") and (match := re.match(r" *(\d+) ([A-Z]+) (\d+) (\d+)", command[5:])):
            serial = int(match.group(1)), match.group(2), int(match.group(3)), int(match.group(4))
            tile = more_itertools.first((t for t in board.deck if t.serialNumber == serial), None)
            if tile is None:
                await matcher.send("未找到此图块。")
            else:
                board.deck.remove(tile)
                board.deck.insert(0, tile)
                await matcher.send("已将此图块置于牌堆顶。")
            return
    await board.parse_command(command, send, delete_func)


matcher_cacason = on_slash_command(name="cacason",
    description="卡卡颂",
    options=[
        SubCommandOption(name="version",
            description="查询卡卡颂版本"),
        SubCommandOption(name="changelog",
            description="查询changelog"),
        SubCommandOption(name="help",
            description="卡卡颂帮助"),
        SubCommandOption(name="rule",
            description="查询卡卡颂扩展及其规则",
            options=[StringOption(name="extension",
                description="扩展编号")]),
        SubCommandOption(name="check",
            description="查询卡卡颂图块内容",
            options=[StringOption(name="extension",
                description="扩展编号")])
    ])

version_doc = "千春桌游大厅：卡卡颂 version" + ".".join(str(c) for c in version) + "。"
changelog_doc = "千春桌游大厅：卡卡颂 changelog\n" + changelog
help_doc = """卡卡颂（1~6人）
对局中直接发送文字，不需要指令前缀：
放图块：坐标加URDL表示朝上的方向，如B3U；放跟随者：位置的小写字母，可加特殊跟随者名称，如a、a大跟随者；不放：跳过。
随时可用：重新查询、查询剩余、查询礼物。其余操作按机器人的提示回复。
Discord：/play cacason begin开始，用菜单选扩展。
QQ：-play.cacason.begin创建或加入，-play.cacason.extension修改扩展，-play.cacason.confirm开始，-play.cacason.end结束。
规则：/cacason rule 或 -cacason.rule，后加扩展编号如ex1查看该扩展。"""

def packName(pack: dict[str, Any]) -> str:
    # 基础版的full_name是一张酷Q图片
    name = pack.get("full_name", pack["name"])
    return pack["name"] if name.startswith("[CQ:") else name
rule_doc = "查看卡卡颂规则（*为包含起始板块）。\n" + \
    '\n'.join((f"ex{pack['id']}. " + packName(pack) + "\n    " +
        '；'.join(f"({chr(ord('a') + i)}) {name}" for i, name in enumerate(pack["things"]) if i not in pack.get("undone", [])) + '。')
        for pack in readPackData()["packs"] if "things" in pack)
def getRule(extension: str) -> str:
    if match := re.match(r'ex(\d+)', extension):
        exa = int(match.group(1))
        for pack in readPackData()["packs"]:
            if pack["id"] == exa and "help" in pack:
                return packName(pack) + "\n" + pack["help"]
    return rule_doc

def checkTiles(extension: str) -> str | MessageSegment:
    match = re.match(r'ex(\d+)([a-z]*)', extension)
    if not match:
        return "请发送扩展编号如ex1ab"
    exa, exb = int(match.group(1)), match.group(2)
    if not exb:
        if exa == 0:
            exb = "a"
        elif exa not in all_extensions:
            return "未找到扩展" + str(exa)
        else:
            exb = all_extensions[exa]
    from PIL import Image, ImageDraw, ImageFont
    from .cacason.ccs_tile import readTileData
    def pos(w: int, h: int, *offsets: tuple[int, int]):
        return w * (64 + 8) + sum(c[0] for c in offsets) + 8, h * (64 + 20) + sum(c[1] for c in offsets) + 20
    all_packs = readTileData({exa: exb})
    if len(all_packs) == 0:
        return "此扩展无图块！"
    ss = list(sorted(set(tileData.serialNumber for tileData in all_packs)))
    s2: dict[str, list[tuple[Image.Image, int]]] = {}
    font_name = ImageFont.truetype("msyhbd.ttc", 16)
    for s in ss:
        if s[1] not in s2:
            s2[s[1]] = []
        l = [tileData.img for tileData in all_packs if tileData.serialNumber == s]
        s2[s[1]].append((l[0], len(l)))
    height = sum((len(x) + 4) // 5 for x in s2.values())
    img = Image.new("RGBA", pos(5, height), "LightCyan")
    dr = ImageDraw.Draw(img)
    y: int = 0
    for l in s2.values():
        for i, (timg, num) in enumerate(l):
            p = (i % 5, y + i // 5)
            img.paste(timg, pos(*p))
            dr.text(pos(*p, (32, 65)), str(num), "black", font_name, "mt")
        y += (len(l) + 4) // 5
    return image(img, 'ccs.png')

@matcher_cacason.handle_sub_command("version")
async def ccs_version():
    await matcher_cacason.send_response(version_doc)
@matcher_cacason.handle_sub_command("changelog")
async def ccs_changelog():
    await matcher_cacason.send_response(changelog_doc)
@matcher_cacason.handle_sub_command("help")
async def ccs_help():
    await matcher_cacason.send_response(help_doc)
@matcher_cacason.handle_sub_command("rule")
async def ccs_rule(extension: CommandOption[str | None]):
    await matcher_cacason.send_response(getRule(extension or ""))
@matcher_cacason.handle_sub_command("check")
async def ccs_check(extension: CommandOption[str | None]):
    await matcher_cacason.send_response(checkTiles(extension or ""))

qq_version = qq_command("cacason.version", des="查询卡卡颂版本")
qq_changelog = qq_command("cacason.changelog", des="查询changelog")
qq_cacason_help = qq_command("cacason.help", des="卡卡颂帮助")
qq_rule = qq_command("cacason.rule", args="[扩展编号]", des="查询卡卡颂扩展及其规则", doc="例：-cacason.rule ex1")
qq_check = qq_command("cacason.check", args="扩展编号", des="查询卡卡颂图块内容", doc="例：-cacason.check ex1ab")
@qq_version.handle()
async def qq_ccs_version():
    await qq_version.send(version_doc)
@qq_changelog.handle()
async def qq_ccs_changelog():
    await qq_changelog.send(changelog_doc)
@qq_cacason_help.handle()
async def qq_ccs_help():
    await qq_cacason_help.send(help_doc)
@qq_rule.handle()
async def qq_ccs_rule(message: Message=CommandArg()):
    await qq_rule.send(getRule(message.extract_plain_text().strip()))
@qq_check.handle()
async def qq_ccs_check(message: Message=CommandArg()):
    await qq_check.send(checkTiles(message.extract_plain_text().strip()))
