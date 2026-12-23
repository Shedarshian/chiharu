"""麻将：指令，以及牌桌在 Discord 和 QQ 上的显示。规则在 helper/majdsl/rules，默认设置在 helper/majdsl/config.toml。

Discord：频道里一张公开的牌局图，点「看手牌」得到只有自己能看见的图和按钮。每发生一件事就换这两张图，每局结束时才发文字。
QQ：只在私聊里玩，别人做的每件事立即发文字，轮到自己时再发图和能做的事。
对局中发「看」重新发图，发「文字」看文字版。图画不出来或发不出去时也用文字版。
"""
import asyncio, re, time
from collections import defaultdict
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any
from nonebot import get_driver, on_message, on_notice
from nonebot.adapters import Bot
from nonebot.adapters.discord import Bot as DiscordBot
from nonebot.adapters.discord import CommandOption, InteractionCreateEvent
from nonebot.adapters.discord.api import (ActionRow, AttachmentSend, Button, ButtonStyle, ComponentType, File, InteractionCallbackMessage,
    InteractionCallbackType, InteractionResponse, MessageFlag, SelectMenu, SelectOption)
from nonebot.adapters.discord.event import GuildMessageCreateEvent, MessageComponentInteractionEvent
from nonebot.adapters.discord.exception import RateLimitException
from nonebot.adapters.onebot.v11 import Bot as QQBot
from nonebot.adapters.onebot.v11 import Message, MessageSegment, PrivateMessageEvent
from nonebot.exception import ActionFailed, NetworkError
from nonebot.log import logger
from nonebot.matcher import Matcher
from nonebot.params import Depends
from . import room as chatroom
from .game import matcher
from .games.maj_ai import AIS
from .games.maj_image import BLUE_FRAME, RED_FRAME, board_scene, draw_board, draw_result, paint, result_scene
from .games.maj_table import SIMPLE, Player, Table, TableError, View, saved_tables, set_hint, tally, wants_hint
from .games.maj_text import (BadMove, NotMove, board_text, end_details, end_text, event_text, find_tiles, group_options, hand_text, hints_text,
    is_plain_discard, option_labels, option_tiles, options_text, parse_move, prompt_text, split_cut, split_marks, split_size, tiles_chinese, waits_text, PASS_WORDS, WIN_WORDS, WINDS)
from .help import to_discord
from .helper.helper import DiscordGroup, DiscordUser, Group, QQUser, User, getGroup, getUser, requireDM, requireNoDM
from .helper.maj_config import config
from .helper.majdsl import Ask, RuleError, calls
from .helper.majdsl.calls import is_win
from .helper.majdsl.expr import halfwidth
from .helper.majdsl.rule import Rule, show_value
from .helper.platform import MAX_LENGTH, find_bot, is_superuser, mention, not_command, qq_command, send_to
from .tools import get_text

ERRORS = (TableError, RuleError)
OPTION_HELP = "选项写成 名字=值，用空格分开，没写的用默认值。"
MOVE_HELP = """轮到你时，机器人会列出能做的事，直接发送文字即可：
打牌：发牌名，如 5m、东、赤5m。m 万，p 筒（饼），s 索（条），也可以写 5万
手切、摸切：刚摸的牌手里也有一张时，只发牌名算摸切，要打手里的那张就发 手切5m。发 摸切 则打出刚摸的牌
吃碰杠：吃、碰、杠。有几种吃法时写上用手里的哪两张，如 吃46
暗杠、加杠：杠5m。能选杠几张时写上张数，如 杠5m5张
立直：立直5m（打出 5m 立直）
和牌：和、荣、自摸都可以
不要：过
看：重新发一张场上的图，带自己的手牌
文字：看文字版
其他文字会转发给同桌的人。想聊的话正好像出牌时，在最前面加一个 '，如 '过"""
PRESET_DOC = """默认每次能吃碰杠时都会询问。填了预设以后，只有出了预设里的牌才问，其他牌自动过。
怎么填：行动名加牌，几条之间用空格分开。
　碰5m：出 5m 时问要不要碰
　吃3m(24)：出 3m 时用手里的 2m 和 4m 吃
　吃5m(34,46)：两种吃法都可以，前面的优先
　碰东白发 杠1s：同一个行动可以写几种牌
　5m：不写行动名，表示 5m 能怎么鸣就怎么问
再加上 direct（或 直接）：出了预设里的牌不再询问，直接鸣。
none（或 不鸣）：完全关闭鸣牌，整场有效，再发一次恢复，这一局填好的牌会留着。Discord 上点牌局图下面的「开关鸣牌」也一样。
off（或 关）：恢复成每次都问。on（或 开）：重新打开；如果还没有填牌，就是全部自动过。
不写内容则查看现在的预设。每次填写都会替换原来的牌。
能和牌时一定会问，不受预设影响。除了 none，每局开始时恢复成每次都问。
例：-play.maj.preset direct 碰白发 吃5m(46)"""

HINT_DOC = """轮到自己打牌时，写出打哪些牌能听牌、听什么、每种还剩几张。剩几张只按自己看得见的牌算；张数随机的规则改写已经出现几张。
默认打开，每个人分别设置，以后的对局也有效。不写内容则切换。
例：-play.maj.hint off"""

PICTURE_WORDS = {"看", "看图", "看牌", "手牌", "看手牌", "牌局", "图"}
TEXT_WORDS = {"文字", "看文字", "文字版"}

# ---- 两个平台共用 ----
def active_of(table: Table) -> set[int]:
    return {table.ask.src} if table.ask and table.ask.window == "turn" and not table.game.over else set()
def frame_of(table: Table, seat: int | None) -> str:
    """这个人的图的边框：轮到他打牌是红色，问他要不要鸣牌、和牌是蓝色。公开的图没有，不然别人会知道他能鸣牌。"""
    if table.ask is None or seat not in table.wait:
        return ""
    return RED_FRAME if table.ask.window == "turn" or table.ask.src < 0 else BLUE_FRAME
async def board_image(table: Table, seat: int | None) -> bytes | None:
    "seat 是看的人，None 是公开的图"
    return await paint(draw_board, board_scene, table.game, table.names, seat, active_of(table), frame_of(table, seat),
        seat is not None and table.players[seat].preset.silent)
async def result_image(table: Table) -> bytes | None:
    return await paint(draw_result, result_scene, table.game, table.names, table.before, *end_details(table.game))

def table_of(user: User) -> Table:
    if (table := Table.seated.get(user)) is None:
        raise TableError("你不在麻将房间里。使用-play.maj.begin创建，或-play.maj.join 房间号加入。")
    return table

def parse_settings(text: str, rule_name: str, chosen: dict) -> tuple[str, dict]:
    """「日麻 食断=关 赤牌=4」在原来的设置上修改。换了规则时选项从默认值重新开始。"""
    given = {}
    for word in halfwidth(text).split():
        name, eq, value = word.partition("=")
        if eq:
            given[name] = value
        elif name in config.names:
            if name != rule_name:
                rule_name, chosen = name, {}
        else:
            raise TableError(f"没有名为{name}的规则，可以选：{' '.join(config.names)}。{OPTION_HELP}")
    chosen = {**chosen, **given}
    config.load(rule_name, chosen)
    return rule_name, chosen

def room_text(table: Table) -> str:
    rule = table.rule
    lines = [rule.about, f"麻将 {table.id}号房间（{len(table.players)}/{table.size}）", f"规则：{rule.name}", options_text(rule, True)]
    lines += [f"· {p.name}" + ("，已准备" if p.ready else "") for p in table.players]
    return "\n".join(line for line in lines if line)

def want_text(rule: Rule, want: calls.Want) -> str:
    text = want.action + want.tile.name # type: ignore
    if want.using:
        text += "(" + "".join(str(rule.kinds[i].rank) for i in want.using) + ")"
    return text

def has_calls(rule: Rule) -> bool:
    return any(a.window == "discard" and not calls.wins(a) for a in rule.actions.values())

def call_state(table: Table, seat: int) -> str:
    """关闭了鸣牌、填了鸣牌预设时，写在自己的手牌上面的提示。都没有时是空的。"""
    preset, lines = table.players[seat].preset, []
    if preset.silent:
        lines.append("【已关闭鸣牌】别人出牌时自动过，能和牌时仍然会问。")
    if preset.wants and (preset.on or preset.mute):
        wants = " ".join(want_text(table.rule, w) for w in preset.wants)
        lines.append(f"【鸣牌预设】{wants}：" + ("现在不起作用，重新打开鸣牌后继续用。" if preset.mute else "出了这些牌时直接鸣，其他牌自动过。" if preset.direct else "出了这些牌时询问，其他牌自动过。"))
    return "\n".join(lines)

async def apply_mute(table: Table, seat: int):
    """关闭鸣牌时，正在问他的鸣牌也算过。"""
    ask = table.ask
    if ask and seat in table.wait and ask.window == "discard" and ask.src >= 0 and table.players[seat].preset.silent and (
            calls.decide(table.players[seat].preset, ask.options[seat]) == calls.PASS):
        await table.answer(seat, None)

def set_preset(table: Table, user: User, text: str) -> str:
    """填写或查看鸣牌预设。"""
    if not table.begun:
        raise TableError("对局还没有开始。")
    seat = table.seat_of(user)
    preset, rule, notes = table.players[seat].preset, table.rule, []
    words = []
    for word in halfwidth(text).split():
        match word.lower():
            case "none" | "不鸣": continue
            case "on" | "开": preset.on = True
            case "off" | "关": preset.on = preset.direct = False
            case "direct" | "直接": preset.on = preset.direct = True
            case "ask" | "询问": preset.on, preset.direct = True, False
            case _: words.append(word)
        preset.mute = False # 写了别的就是要重新鸣牌
    if text.strip().lower() in ("none", "不鸣"):
        preset.toggle()
    if words:
        try:
            wants = calls.parse(rule, " ".join(words))
        except (RuleError, IndexError, ValueError) as e:
            raise TableError(f"看不懂这个预设：{e}\n使用-help play.maj.preset查看写法。") from None
        preset.wants, preset.on = wants, True
        for want, ways in calls.questions(table.game, table.game.players[seat], wants):
            ways = [f"{action}{want.tile.name}({''.join(str(rule.kinds[i].rank) for i in using)})" # type: ignore
                if rule.suits[want.tile.suit].numeric and len(set(using)) > 1 else f"{action}{want.tile.name}" for action, using in ways] # type: ignore
            notes.append(f"{want_text(rule, want)} 有几种鸣法：{'、'.join(ways)}。写明其中一种就不会再问选哪种，想要几种都行就按先后全部写上。")
    if preset.mute:
        state = call_state(table, seat)
    elif not preset.on:
        state = "鸣牌预设：关，每次都会询问。"
    else:
        wants = " ".join(want_text(rule, w) for w in preset.wants)
        state = f"鸣牌预设：{wants}\n出了这些牌时{'直接鸣' if preset.direct else '询问'}，其他牌自动过。" if wants else "鸣牌预设：没有填牌，全部自动过。"
        state += "能和牌时仍然会问。"
    return "\n".join([state] + notes)

def hint_of(table: Table, seat: int) -> str:
    """轮到这个座位打牌时的听牌提示，他关掉了就是空的。"""
    ask, user = table.ask, table.players[seat].user
    if ask is None or ask.window != "turn" or seat not in table.wait or user is None or not wants_hint(user):
        return ""
    return hints_text(table.game, seat, ask.options[seat])

def change_hint(user: User, text: str) -> str:
    """开关听牌提示，不写内容就是换成另一个。"""
    words = {"on": True, "开": True, "off": False, "关": False, "": not wants_hint(user)}
    if (on := words.get(text.strip().lower())) is None:
        return "请写 on 或 off，不写则切换。"
    set_hint(user, on)
    return "听牌提示：开。轮到你打牌时，会写出打哪些牌能听牌、听什么、各剩几张。" if on else "听牌提示：关。"

def rule_text(name: str) -> str:
    if not name:
        lines = [f"{n}：{config.load(n).name}" + ("（默认）" if n == config.default else "") for n in config.names]
        return "可以选的规则：\n" + "\n".join(lines) + "\n使用-play.maj.rule 规则名 查看选项和番种。"
    if name not in config.names:
        raise TableError(f"没有名为{name}的规则，可以选：{' '.join(config.names)}")
    rule = config.load(name)
    yaku = [f"{y.name} {y.value.src}" if re.fullmatch(r"\d+\w*", y.value.src) else y.name for y in rule.yaku if y.value.src != "0"]
    about = f"{rule.about}\n" if rule.about else ""
    return f"{rule.name}\n{about}【选项】\n{options_text(rule)}\n开始时这样写：-play.maj.begin {name}" + (
        f" {next(iter(rule.options))}={show_value(next(iter(rule.options.values())).values[-1])}" if rule.options else "") + f"\n【番种】\n{'、'.join(yaku)}"

def stats_text(user: User, name: str) -> str:
    tallies = tally(user)
    if name:
        tallies = {k: v for k, v in tallies.items() if k == name}
    if not tallies:
        return "还没有统计数据。只统计没有电脑参加的对局。"
    lines = []
    for rule_name, t in tallies.items():
        lines.append(f"【{rule_name}】")
        for key, value in t.show().items():
            if key == "常见番种":
                value = "、".join(f"{n}×{c}" for n, c in value) or "-"
            elif key == "最高一局":
                value = f"{value[0]}（{'、'.join(value[1])}）" if value else "-"
            lines.append(f"{key}：{value}")
    return "\n".join(lines)

def start_text(table: Table) -> str:
    """开局时的提示：座次，以及怎么填鸣牌预设。规则里没有鸣牌时只有座次。"""
    rule = table.rule
    start = "对局开始！座次随机：" + "　".join(f"{WINDS[i] if i < len(WINDS) else i + 1} {name}" for i, name in enumerate(table.names))
    if not has_calls(rule):
        return start
    names = [a.name for a in rule.actions.values() if a.window == "discard" and not calls.wins(a)]
    example = "碰5m 吃3m(24)" if {"碰", "吃"} <= set(names) else f"{names[0]}5m"
    return f"""{start}
【鸣牌预设】现在每次能鸣牌时都会问你。可以预先填好想鸣的牌，只有出了这些牌才问，其他牌自动过：
　-play.maj.preset {example}：出了这些牌时问你
　-play.maj.preset direct {example}：出了这些牌时不问，直接鸣
　-play.maj.preset none：整场都不鸣牌，再发一次恢复
　-play.maj.preset off：恢复成每次都问
能和牌时一定会问。填的牌只管这一局，下一局要重新填。详细写法：-help play.maj.preset"""

async def end_table(table: Table, user: User) -> None:
    table.close()
    await table.view.finish(f"{user.name} 中止了对局。")

async def attempt(sending: Awaitable) -> Any:
    """发送失败时只记录，不能让牌局停下来。"""
    try:
        return await sending
    except (ActionFailed, NetworkError) as e:
        logger.warning(f"麻将消息发送失败：{e!r}")

# ---- QQ ----
class QQView(View):
    def __init__(self, table: Table):
        super().__init__(table)
        self.fresh: set[int] = set() # 这一局已经看过图的座位
        self.seen: dict[int, Ask | None] = {} # 座位: 上一张图是哪次询问时发的，同一次询问不发两张
        self.chat = chatroom.open_room(f"麻将{table.id}号房间", auto=True)
    async def send(self, player: Player, message: str | Message) -> bool:
        if player.user and (bot := find_bot(player.user)):
            return await attempt(send_to(bot, player.place, message)) is not None # type: ignore
        return False
    async def send_all(self, text: str, but: User | None = None):
        await asyncio.gather(*(self.send(p, text) for p in self.table.humans if p.user != but))
    async def send_image(self, player: Player, image: bytes | None, text: str, instead: str):
        """发图和下面的 text，没有图或者发不出去时发 instead。"""
        if image is None or not await self.send(player, Message([MessageSegment.image(image)] + [MessageSegment.text(text)] * bool(text))):
            await self.send(player, instead)
    async def room(self, but: User | None = None):
        await self.send_all(room_text(self.table), but)
    async def events(self, events: list[tuple], typed: set[int]):
        "每个人立即收到别人做了什么；自己刚发的操作不重复，预设替他做的要告诉他"
        sending = []
        for i, player in enumerate(self.table.players):
            if player.user is None:
                continue
            lines = [event_text(self.table.game, self.table.names, e, i) for e in events if not (e[0] == "act" and e[1] == i and i in typed)]
            text = "\n".join(line for line in lines if line)
            if i not in self.fresh and not self.table.game.over: # 开局第一条消息带上图
                sending.append(self.show(i, text, prompt=False))
            elif text:
                sending.append(self.send(player, text))
        await asyncio.gather(*sending)
    async def show(self, seat: int, text: str = "", prompt: bool = True):
        """发牌局图，下面依次是 text、听的牌、能做的事。"""
        self.fresh.add(seat)
        self.seen[seat] = self.table.ask
        notes = [text, call_state(self.table, seat), waits_text(self.table.game, seat)]
        if prompt:
            notes.append(self.prompt_line(seat))
        instead = "\n".join(filter(None, [self.state(seat, prompt), text]))
        await self.send_image(self.table.players[seat], await board_image(self.table, seat), "\n".join(filter(None, notes)), instead)
    def prompt_line(self, seat: int) -> str:
        ask = self.table.ask
        if ask is None or seat not in self.table.wait:
            return ""
        return "\n".join(filter(None, [hint_of(self.table, seat), prompt_text(self.table.rule, ask, ask.options[seat])]))
    def state(self, seat: int, prompt: bool = True) -> str:
        """文字版的场面和手牌。"""
        lines = [board_text(self.table.game, self.table.names, seat), call_state(self.table, seat), hand_text(self.table.game, seat)]
        return "\n".join(filter(None, lines + [self.prompt_line(seat)] * prompt))
    async def prompt(self, seats: list[int]):
        await asyncio.gather(*(self.send(self.table.players[i], self.prompt_line(i)) if self.seen.get(i) is self.table.ask else self.show(i) for i in seats))
    async def answered(self, seat: int):
        pass
    async def round_end(self):
        table = self.table
        image, text = await result_image(table), end_text(table.game, table.names, table.before)
        await asyncio.gather(*(self.send_image(p, image, text, text) for p in table.humans))
        self.fresh = set()
    async def finish(self, text: str):
        chatroom.close(self.chat)
        await self.send_all(text)

private = [Depends(requireDM)]
qq_begin = qq_command("play.maj.begin", args="[规则] [选项=值 …]", des="创建麻将房间",
    doc=f"请私聊使用。不写规则时用默认的{config.default}。{OPTION_HELP}\n规则有：{' '.join(config.names)}。-play.maj.rule 规则名 查看每个规则的选项。\n"
        "例：-play.maj.begin：默认规则，默认选项。\n-play.maj.begin 国标 花牌=关：不加花牌的国标。\n-play.maj.begin 日麻 局数=东风 赤牌=4\n"
        "创建后把房间号告诉其他人，用-play.maj.join加入；人不够时用-play.maj.addai补电脑。全员-play.maj.confirm后开始。")
qq_join = qq_command("play.maj.join", args="房间号", des="加入麻将房间", doc="请私聊使用。加入后私聊说的话会转发给同桌的人。\n例：-play.maj.join 1")
qq_quit = qq_command("play.maj.quit", des="退出未开始的麻将房间", doc="已经开始的对局用-play.maj.end中止。")
qq_confirm = qq_command("play.maj.confirm", des="改变准备状态，全员准备则开始游戏", doc="再发一次取消准备。修改规则或选项后，所有人需要重新准备。")
qq_option = qq_command("play.maj.option", args="[规则] [选项=值 …]", des="查看或修改房间的规则和选项",
    doc=f"房间里的任何人都可以在开始前修改。{OPTION_HELP}换规则时选项恢复默认。不写内容则查看现在的选项和每一项的意思。\n"
        "例：-play.maj.option 花牌=关 起和=1\n-play.maj.option 日麻 食断=关")
qq_addai = qq_command("play.maj.addai", args="[人数] [简单]", des="添加电脑玩家", doc="不写人数则补满空位，写负数则去掉电脑。电脑默认摸什么打什么，不鸣牌也不和牌。\n"
    "加上 简单：按牌理打的电脑，会立直、鸣牌、和牌，不防守，只有日麻能用。\n例：-play.maj.addai 2\n-play.maj.addai 3 简单\n-play.maj.addai -1")
qq_end = qq_command("play.maj.end", args="[房间号]", des="中止麻将对局", doc="同桌的任何人都可以中止。写房间号可以中止别人的对局，仅限管理者。")
qq_preset = qq_command("play.maj.preset", args="[on | off | direct | none] [碰5m 吃3m(24) …]", des="鸣牌预设：只询问预计要鸣的牌", doc=PRESET_DOC)
qq_hint = qq_command("play.maj.hint", args="[on | off]", des="开关麻将的听牌提示", doc=HINT_DOC)
qq_rule = qq_command("play.maj.rule", args="[规则]", des="查看可选的麻将规则、选项和番种", doc="不写规则名则列出全部规则。\n例：-play.maj.rule 日麻")
qq_stats = qq_command("play.maj.stats", args="[规则]", des="查看自己的麻将统计", doc="和牌率、放铳率、常见番种等，按规则分开。有电脑参加的对局不计入。\n例：-play.maj.stats 国标")

@qq_begin.handle(parameterless=private)
async def on_qq_begin(text: str = Depends(get_text), group: Group = Depends(getGroup), user: QQUser = Depends(getUser)):
    try:
        table = Table.create(user, group, *parse_settings(text, config.default, {}), QQView)
    except ERRORS as e:
        await qq_begin.finish(str(e))
    chatroom.enter(table.view.chat, user) # type: ignore
    await qq_begin.finish(room_text(table) + f"\n其他人私聊我 -play.maj.join {table.id} 加入，-play.maj.addai 补电脑，-play.maj.confirm 准备。\n"
        "加入后，不是指令也不是出牌的文字会转发给同桌的人。-help play.maj 查看全部指令。")
@qq_join.handle(parameterless=private)
async def on_qq_join(text: str = Depends(get_text), group: Group = Depends(getGroup), user: QQUser = Depends(getUser)):
    table = Table.tables.get(int(text)) if text.isdecimal() else None
    if table is None:
        await qq_join.finish("没有这个房间。")
    try:
        table.join(user, group)
    except ERRORS as e:
        await qq_join.finish(str(e))
    chatroom.enter(table.view.chat, user) # type: ignore
    await table.view.room()
@qq_quit.handle()
async def on_qq_quit(user: QQUser = Depends(getUser)):
    try:
        table = table_of(user)
        table.quit(user)
    except ERRORS as e:
        await qq_quit.finish(str(e))
    chatroom.leave(user)
    if table.closed:
        chatroom.close(table.view.chat) # type: ignore
    await qq_quit.send("已退出房间。" + "房间已关闭。" * table.closed)
    await table.view.room()
@qq_confirm.handle()
async def on_qq_confirm(user: QQUser = Depends(getUser)):
    try:
        table = table_of(user)
        table.toggle_ready(user)
    except ERRORS as e:
        await qq_confirm.finish(str(e))
    await room_changed(table)
async def room_changed(table: Table):
    """QQ 房间里的准备状态或人数变了：能开始就开始，否则告诉大家现在的情况。"""
    if table.can_start:
        table.draw_seats()
        await table.view.send_all(start_text(table) + "\n发送 帮助 查看怎么出牌。") # type: ignore
        table.start()
    else:
        await table.view.room()
@qq_option.handle()
async def on_qq_option(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    try:
        table = table_of(user)
        if not text:
            await qq_option.finish(f"规则：{table.rule.name}\n{options_text(table.rule)}")
        table.set_rule(*parse_settings(text, table.rule_name, table.chosen))
    except ERRORS as e:
        await qq_option.finish(str(e))
    await table.view.room()
@qq_addai.handle()
async def on_qq_addai(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    try:
        table = table_of(user)
        table.set_ai(*parse_ai(text, table))
    except ERRORS as e:
        await qq_addai.finish(str(e))
    await room_changed(table) # 大家都准备好了只差人时，补满就开始
def parse_ai(text: str, table: Table) -> tuple[int, str]:
    """「3 简单」：人数和打法，都可以不写。"""
    count, ai = max(1, table.size - len(table.players)), ""
    for word in halfwidth(text).split():
        if word in AIS:
            ai = word
        elif re.fullmatch(r"-?\d{1,2}", word):
            count = int(word)
        else:
            raise TableError(f"人数请写数字，打法可以写：{' '.join(AIS)}。")
    return count, ai
@qq_end.handle()
async def on_qq_end(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    table = Table.seated.get(user)
    if text:
        if not is_superuser(user):
            await qq_end.finish("只有管理者可以中止别人的对局。")
        table = Table.tables.get(int(text)) if text.isdecimal() else None
    if table is None:
        await qq_end.finish("没有这个房间。" if text else "你不在麻将房间里。")
    players = table.humans
    await end_table(table, user)
    if user not in [p.user for p in players]:
        await qq_end.finish("已中止。")
@qq_preset.handle()
async def on_qq_preset(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    try:
        table = table_of(user)
        reply = set_preset(table, user, text)
    except ERRORS as e:
        await qq_preset.finish(str(e))
    await qq_preset.send(reply)
    await apply_mute(table, table.seat_of(user))
@qq_hint.handle()
async def on_qq_hint(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    await qq_hint.finish(change_hint(user, text))
@qq_rule.handle()
async def on_qq_rule(text: str = Depends(get_text)):
    try:
        reply = rule_text(text)
    except ERRORS as e:
        reply = str(e)
    await qq_rule.finish(reply)
@qq_stats.handle()
async def on_qq_stats(text: str = Depends(get_text), user: QQUser = Depends(getUser)):
    await qq_stats.finish(stats_text(user, text))

async def in_qq_table(event: PrivateMessageEvent) -> bool:
    return any(user.user_id == event.user_id and table.begun for user, table in Table.seated.items() if isinstance(user, QQUser))
move = on_message(rule=in_qq_table, priority=-1, block=False) # 先于聊天室的转发
@move.handle()
async def on_move(event: PrivateMessageEvent, this: Matcher, user: QQUser = Depends(getUser), is_text: bool = Depends(not_command)):
    """对局中的私聊文字：是出牌就执行，不是就留给聊天室转发。"""
    table = Table.seated.get(user)
    text = event.message.extract_plain_text().strip()
    if not is_text or table is None or not text or len(event.message) != len(event.message["text"]) or text[0] in "'’‘＇":
        return
    seat = table.seat_of(user)
    if text in ("帮助", "help", "?", "？"):
        this.stop_propagation()
        await move.finish(MOVE_HELP + "\n其他指令：-help play.maj")
    view: QQView = table.view # type: ignore
    if text in PICTURE_WORDS:
        this.stop_propagation()
        await view.show(seat)
        return
    if text in TEXT_WORDS:
        this.stop_propagation()
        await move.finish(view.state(seat))
    ask = table.ask
    try:
        if ask is None or seat not in table.wait:
            if looks_like_move(table.rule, text): # 抢先发的出牌不能转发出去，会泄露手牌
                raise BadMove("现在还没有轮到你。想聊天请在前面加一个 ' 。")
            return
        index = parse_move(table.rule, ask, ask.options[seat], text)
    except NotMove:
        return
    except BadMove as e:
        this.stop_propagation()
        await move.finish(str(e))
    this.stop_propagation()
    await table.answer(seat, index)

def looks_like_move(rule: Rule, text: str) -> bool:
    text, cut = split_cut(halfwidth(text).replace(" ", ""))
    text, _ = split_size(text)
    if text.lower() in PASS_WORDS | WIN_WORDS or cut and not text:
        return True
    name = next((a for a in sorted([*rule.actions, "杠"], key=len, reverse=True) if text.startswith(a)), "")
    try:
        return bool(find_tiles(rule, split_marks(text[len(name):])[0], None)) or bool(name) and text == name
    except (RuleError, IndexError):
        return False

# ---- Discord ----
TOKEN_LIFE = 14 * 60 # Discord 的互动 15 分钟后就不能再修改
COLUMNS, MAX_BUTTONS = 5, 25
EDIT_GAP = 1.0 # 两次换图至少隔几秒。Discord 限制同一个频道里修改消息的次数
FILE = "maj.png"

@dataclass
class HandPanel:
    "一个人只有自己能看见的手牌消息"
    app: Any
    token: str
    time: float

def rows(buttons: list[Button]) -> list:
    return [ActionRow(components=buttons[i:i + COLUMNS]) for i in range(0, len(buttons), COLUMNS)] # type: ignore

def with_image(image: bytes | None) -> dict:
    """发送或修改消息时带上图片的参数。修改时原来的图会被换掉。"""
    return dict(files=[File(filename=FILE, content=image)], attachments=[AttachmentSend(filename=FILE)]) if image else {}

class DiscordView(View):
    def __init__(self, table: Table):
        super().__init__(table)
        self.message_id: Any = None # 房间的消息
        self.board_id: Any = None # 牌局图
        self.dirty = self.renew = False # 图要更新；要发新的而不是修改原来的
        self.edited = 0.0 # 上次换图的时间
        self.painting: asyncio.Task | None = None
        self.panels: dict[int, HandPanel] = {}
        self.pings: dict[int, Any] = {} # 座位: 提醒他行动的消息
        self.framed: set[int] = set() # 手牌图上现在有边框的座位
        self.locks: defaultdict[int, asyncio.Lock] = defaultdict(asyncio.Lock) # 同一个人的手牌消息依次修改，最后留下的才是最新的
        self.editing = "" # 正在修改的选项
    @property
    def channel(self) -> DiscordGroup:
        return next(p.place for p in self.table.humans) # type: ignore
    def id(self, *args) -> str:
        return ":".join(map(str, ("maj", self.table.id, *args)))
    async def call(self, api: str, **kwargs) -> Any:
        if (bot := find_bot(self.channel)) is None:
            return None
        return await attempt(bot.call_api(api, **kwargs))
    async def post(self, text: str, components: list | None = None, edit: Any = None, image: bytes | None = None) -> Any:
        "发送，或者修改 edit 这条消息，返回消息编号"
        kwargs = dict(channel_id=self.channel.channel_id, content=text[:MAX_LENGTH], components=components or []) | with_image(image)
        if edit is not None:
            return edit if await self.call("edit_message", message_id=edit, **kwargs) else None
        sent = await self.call("create_message", **kwargs)
        return sent and sent.id
    # ---- 房间 ----
    def room_components(self) -> list:
        table = self.table
        out = rows([Button(style=ButtonStyle.Primary, label="加入", custom_id=self.id("join")),
            Button(style=ButtonStyle.Secondary, label="退出", custom_id=self.id("quit")),
            Button(style=ButtonStyle.Success, label="准备", custom_id=self.id("confirm")),
            Button(style=ButtonStyle.Secondary, label="添加电脑", custom_id=self.id("addai"))]
            + [Button(style=ButtonStyle.Secondary, label="添加电脑（简单）", custom_id=self.id("addsimple"))] * table.simple_ok)
        def menu(name: str, placeholder: str, options: list[SelectOption]):
            out.append(ActionRow(components=[SelectMenu(type=ComponentType.StringSelect, custom_id=self.id(name), placeholder=placeholder, options=options)]))
        menu("rule", "规则", [SelectOption(label=n, value=n, default=n == table.rule_name) for n in config.names[:25]])
        options = table.rule.options
        if options:
            menu("option", "修改选项", [SelectOption(label=f"{c.name} = {show_value(table.rule.chosen[c.name])}", value=c.name,
                description=c.doc[:100] or c.name, default=c.name == self.editing) for c in list(options.values())[:25]])
        if c := options.get(self.editing):
            menu("value", f"{c.name}改成", [SelectOption(label=f"{c.name} = {show_value(v)}", value=show_value(v),
                default=v == table.rule.chosen[c.name]) for v in c.values[:25]])
        return out
    async def room(self, but: User | None = None):
        if self.table.closed:
            if self.message_id:
                await self.post(f"麻将 {self.table.id}号房间已关闭。", edit=self.message_id)
            return
        self.message_id = await self.post(room_text(self.table), self.room_components(), self.message_id)
    async def changed(self):
        """用斜杠指令改了准备状态或人数之后：更新房间消息，能开始就开始。"""
        if not self.table.can_start:
            await self.room()
            return
        self.table.draw_seats()
        text = room_text(self.table) + "\n" + to_discord(start_text(self.table))
        self.message_id = await self.post(text, edit=self.message_id)
        if self.table.can_start: # 发送期间可能已经用按钮开始了
            self.message_id = None # 场面另发一条
            self.table.start()
    # ---- 牌局图 ----
    def update(self, renew: bool = False):
        """让牌局图变成最新的，不等它完成。短时间里多次调用只换一次图。"""
        self.dirty = True
        self.renew = self.renew or renew
        if self.painting is None or self.painting.done():
            self.painting = asyncio.create_task(self.keep_painting())
    async def keep_painting(self):
        failed = 0
        while self.dirty:
            if self.board_id and not self.renew:
                await asyncio.sleep(max(0, self.edited + EDIT_GAP - time.time()))
            self.dirty = False
            try:
                await self.show_board()
                failed = 0
            except RateLimitException: # 太快了，等一会儿再换
                failed += 1
                self.dirty = failed < 4
                await asyncio.sleep(EDIT_GAP * failed)
            except (ActionFailed, NetworkError) as e: # 消息被删掉了，或者网络断开，下次发新的
                logger.warning(f"麻将换图失败：{e!r}")
                self.renew = True
            self.edited = time.time()
    async def flush(self):
        if self.painting:
            await self.painting
    async def show_board(self):
        """换图。有人要求时在频道最下面发新的，原来的删掉。"""
        if (bot := find_bot(self.channel)) is None:
            return
        channel, table = self.channel.channel_id, self.table
        image = await board_image(table, None)
        text = "" if image else self.board_words()
        if self.board_id and not self.renew:
            await bot.edit_message(channel_id=channel, message_id=self.board_id, content=text, **with_image(image))
            return
        old = self.board_id
        self.board_id = (await bot.create_message(channel_id=channel, content=text or None, components=rows([ # type: ignore
            Button(style=ButtonStyle.Primary, label="看手牌", custom_id=self.id("hand")),
            Button(style=ButtonStyle.Secondary, label="重发", custom_id=self.id("renew")),
            *[Button(style=ButtonStyle.Secondary, label="开关鸣牌", custom_id=self.id("mute"))] * has_calls(table.rule)]), **with_image(image))).id
        self.renew = False
        await self.remove(old)
    def board_words(self) -> str:
        """画不出图时用的文字。"""
        table = self.table
        turn = [f"轮到 {table.names[seat]}" for seat in active_of(table)]
        return "\n".join([board_text(table.game, table.names)] + turn)[:MAX_LENGTH]
    async def events(self, events: list[tuple], typed: set[int]):
        self.update()
        seats = {e[1] for e in events} | self.framed - self.table.wait # 手牌有变化的人，和不用再选的人
        await asyncio.gather(*(self.refresh(i) for i in seats if i in self.panels))
    async def prompt(self, seats: list[int]):
        self.update()
        if self.board_id is None: # 开局时先有图，再提醒
            await self.flush()
        await asyncio.gather(*(self.remind(i) for i in seats))
    async def remind(self, seat: int):
        if await self.refresh(seat):
            return
        user = self.table.players[seat].user
        what = "轮到你了" if self.table.ask and self.table.ask.window == "turn" else "请选择"
        sent = await self.post(f"{mention(user)} {what}，点「看手牌」。", [ActionRow(components=[ # type: ignore
            Button(style=ButtonStyle.Primary, label="看手牌", custom_id=self.id("hand"))])])
        if seat in self.table.wait:
            self.pings[seat] = sent
        else: # 发送期间已经回答了
            await self.remove(sent)
    async def remove(self, message_id: Any):
        if message_id:
            await self.call("delete_message", channel_id=self.channel.channel_id, message_id=message_id)
    async def answered(self, seat: int):
        await self.remove(self.pings.pop(seat, None))
    async def round_end(self):
        self.update()
        await self.flush()
        table = self.table
        image, text = await result_image(table), end_text(table.game, table.names, table.before)
        if image is None or not await self.post(text, image=image):
            await self.post(text)
        if self.board_id: # 这一局的图留着，去掉按钮
            await self.call("edit_message", channel_id=self.channel.channel_id, message_id=self.board_id, components=[])
        self.board_id = None
    async def finish(self, text: str):
        if self.painting:
            self.dirty = False
            await self.flush()
        for message_id in self.pings.values():
            await self.remove(message_id)
        if not self.table.begun and self.message_id:
            await self.post(f"麻将 {self.table.id}号房间已关闭。", edit=self.message_id)
        await self.post(text)
    # ---- 手牌 ----
    def is_open(self, seat: int) -> bool:
        """他的手牌消息还能不能修改"""
        return seat in self.panels and time.time() - self.panels[seat].time <= TOKEN_LIFE
    async def refresh(self, seat: int) -> bool:
        "更新已经打开的手牌，返回是否成功"
        async with self.locks[seat]:
            if not self.is_open(seat):
                self.framed.discard(seat)
                return False
            panel = self.panels[seat]
            image = await self.hand_image(seat)
            text, components = self.hand(seat, picture=image is not None)
            return bool(await self.call("edit_origin_interaction_response", application_id=panel.app, interaction_token=panel.token,
                content=text, components=components, **with_image(image)))
    async def hand_image(self, seat: int) -> bytes | None:
        (self.framed.add if frame_of(self.table, seat) else self.framed.discard)(seat)
        return await board_image(self.table, seat)
    async def open_hand(self, bot: Bot, event: InteractionCreateEvent, seat: int, update: bool = False):
        """回应斜杠指令或按钮，给出手牌。"""
        self.panels[seat] = HandPanel(event.application_id, event.token, time.time())
        async with self.locks[seat]:
            image = await self.hand_image(seat)
            await respond_to(bot, event, *self.hand(seat, picture=image is not None), update=update, image=image)
    def hand(self, seat: int, mode: str = "", picture: bool = True) -> tuple[str, list]:
        """手牌消息的文字和按钮。mode 是正在选牌的行动，如 立直。picture: 手牌已经画在图里了，不用再写。"""
        table = self.table
        text = "\n".join(filter(None, [call_state(table, seat), waits_text(table.game, seat) if picture else hand_text(table.game, seat)]))
        if seat not in table.wait or table.ask is None:
            return (text + "\n等待其他玩家。").strip(), []
        ask, rule = table.ask, table.rule
        options = ask.options[seat]
        drawn = table.game.players[seat].drawn
        def place(i: int) -> list: # 和图里手牌的顺序一样：按牌的大小排，刚摸的牌在最后
            return [(t is drawn, t.kind.idx) for t in option_tiles(options[i])]
        groups = {name: sorted(indices, key=place) for name, indices in group_options(options).items()}
        if ask.window != "turn" and ask.tiles:
            text += f"\n{table.names[ask.src]} 打出了 {tiles_chinese(rule, ask.tiles)}，要怎么做？"
        labels = option_labels(rule, options, tiles_chinese)
        if hint := hint_of(table, seat):
            text += "\n" + hint
        def button(i: int) -> Button:
            o = options[i]
            style = ButtonStyle.Success if is_win(o) else ButtonStyle.Secondary if is_plain_discard(o) or mode else ButtonStyle.Primary
            return Button(style=style, label=labels[i] or o.action.name, custom_id=self.id("p", table.serial, i))
        if mode in groups:
            if len(groups[mode]) >= MAX_BUTTONS:
                return (text + f"\n{mode}：请选牌").strip(), self.tile_menu(seat, mode, options[groups[mode][0]])
            back = Button(style=ButtonStyle.Danger, label="返回", custom_id=self.id("m", table.serial, ""))
            return (text + f"\n{mode}：请选牌").strip(), rows([button(i) for i in groups[mode]] + [back])
        tiles: list[Button] = []
        others: list[Button] = []
        for name, indices in groups.items():
            if name == "打":
                tiles = [button(i) for i in indices]
            elif len(indices) > 3:
                others.append(Button(style=ButtonStyle.Primary, label=f"{name}…", custom_id=self.id("m", table.serial, name)))
            else:
                others += [button(i) for i in indices]
        if ask.window != "turn" and ask.src >= 0:
            others.append(Button(style=ButtonStyle.Danger, label="过", custom_id=self.id("p", table.serial, "pass")))
        if tiles:
            text += "\n轮到你了，点要打的牌" + ("，或者其他操作。" if others else "。")
        return text.strip(), (rows(tiles) + rows(others))[:COLUMNS]
    def tile_menu(self, seat: int, mode: str, sample) -> list:
        count, me = len(option_tiles(sample)), self.table.game.players[seat]
        tiles = sorted(me.hand, key=lambda t: (t is me.drawn, t.kind.idx))
        return [ActionRow(components=[SelectMenu(type=ComponentType.StringSelect, custom_id=self.id("s", self.table.serial, mode),
            placeholder=f"选 {count} 张牌", min_values=count, max_values=count,
            options=[SelectOption(label=tiles_chinese(self.table.rule, [t]), value=str(t.id)) for t in tiles[:25]])])]

async def respond_to(bot: Bot, event: InteractionCreateEvent, text: str, components: list | None = None,
        update: bool = False, hidden: bool = True, image: bytes | None = None):
    """回应斜杠指令或按钮。hidden: 只有这个人能看见。update: 修改按钮所在的消息，没有给 image 时原来的图不变。"""
    await attempt(bot.create_interaction_response(interaction_id=event.id, interaction_token=event.token, response=InteractionResponse(
        type=InteractionCallbackType.UPDATE_MESSAGE if update else InteractionCallbackType.CHANNEL_MESSAGE_WITH_SOURCE,
        data=InteractionCallbackMessage(content=text[:MAX_LENGTH], components=components or [],
            flags=MessageFlag.EPHEMERAL if hidden and not update else None, **with_image(image)))))

ROOM_VERBS = ("join", "quit", "confirm", "addai", "addsimple", "rule", "option", "value")
async def in_maj_message(event: MessageComponentInteractionEvent) -> bool:
    return event.data.custom_id.startswith("maj:")
press = on_notice(rule=in_maj_message)
@press.handle()
async def on_press(bot: DiscordBot, event: MessageComponentInteractionEvent, group: Group = Depends(getGroup), user: User = Depends(getUser)):
    _, id, verb, *args = event.data.custom_id.split(":")
    table = Table.tables.get(int(id))
    if table is None or not isinstance(view := table.view, DiscordView):
        if verb in ROOM_VERBS: # 没开始的房间在机器人重启后就没有了，换掉房间消息，免得别人再点
            await respond_to(bot, event, f"麻将 {id}号房间已关闭（机器人重新启动过），请用 /play maj begin 重新创建。", update=True)
        else:
            await respond_to(bot, event, "这个房间已经关闭了。")
        return
    values = event.data.values or []
    try:
        if verb in ROOM_VERBS:
            await press_room(bot, event, table, view, verb, values, group, user)
            return
        if verb == "renew" and table.begun: # 旁观的人也可以点
            await attempt(bot.create_interaction_response(interaction_id=event.id, interaction_token=event.token,
                response=InteractionResponse(type=InteractionCallbackType.DEFERRED_UPDATE_MESSAGE)))
            view.update(renew=True)
            return
        if Table.seated.get(user) is not table:
            raise TableError("你不在这局里。")
        if not table.begun:
            raise TableError("对局还没有开始。")
        seat = table.seat_of(user)
        if verb == "mute":
            await press_mute(bot, event, table, view, seat)
            return
        await press_hand(bot, event, table, view, seat, verb, args, values)
    except ERRORS as e:
        await respond_to(bot, event, str(e))

async def press_room(bot: Bot, event: InteractionCreateEvent, table: Table, view: DiscordView, verb: str, values: list[str], group: Group, user: User):
    if verb == "join":
        table.join(user, group)
    elif Table.seated.get(user) is not table:
        raise TableError("你不在这个房间里。")
    match verb:
        case "quit": table.quit(user)
        case "confirm": table.toggle_ready(user)
        case "addai": table.set_ai(1)
        case "addsimple": table.set_ai(1, SIMPLE)
        case "rule":
            table.set_rule(*parse_settings(values[0], table.rule_name, table.chosen))
            view.editing = ""
        case "option":
            table.check_not_begun()
            view.editing = values[0]
        case "value": table.set_rule(*parse_settings(f"{view.editing}={values[0]}", table.rule_name, table.chosen))
    if table.closed:
        await respond_to(bot, event, f"麻将 {table.id}号房间已关闭。", update=True)
    elif table.can_start: # 准备或者补满电脑之后
        table.draw_seats()
        await respond_to(bot, event, room_text(table) + "\n" + to_discord(start_text(table)), update=True)
        view.message_id = None # 场面另发一条
        table.start()
    else:
        await respond_to(bot, event, room_text(table), view.room_components(), update=True)

async def press_mute(bot: Bot, event: InteractionCreateEvent, table: Table, view: DiscordView, seat: int):
    """开关鸣牌。手牌已经打开时直接改那一张，没有打开时给他一张新的，图和文字里都看得到现在的状态。"""
    table.players[seat].preset.toggle()
    if not view.is_open(seat):
        await apply_mute(table, seat)
        await view.open_hand(bot, event, seat)
        return
    await attempt(bot.create_interaction_response(interaction_id=event.id, interaction_token=event.token,
        response=InteractionResponse(type=InteractionCallbackType.DEFERRED_UPDATE_MESSAGE)))
    await apply_mute(table, seat)
    await view.refresh(seat)

async def press_hand(bot: Bot, event: MessageComponentInteractionEvent, table: Table, view: DiscordView, seat: int, verb: str,
        args: list[str], values: list[str]):
    if verb == "hand":
        await view.open_hand(bot, event, seat)
        return
    serial, what = int(args[0]), args[1]
    if serial != table.serial or seat not in table.wait or table.ask is None:
        await view.open_hand(bot, event, seat, update=True) # 过期的按钮，换成现在的
        return
    view.panels[seat] = HandPanel(event.application_id, event.token, time.time())
    options = table.ask.options[seat]
    if verb == "m":
        await respond_to(bot, event, *view.hand(seat, what), update=True)
        return
    if verb == "s": # 选好的几张牌
        hand = {str(t.id): t for t in table.game.players[seat].hand}
        look = lambda tiles: sorted((t.kind.idx, *sorted(t.marks)) for t in tiles)
        same = [i for i in group_options(options)[what] if look(option_tiles(options[i])) == look(hand[v] for v in values)]
        # 一样的牌里，手切和摸切按选的是哪一张来分
        index = max(same, key=lambda i: sum(str(t.id) in values for t in option_tiles(options[i])), default=None)
        if index is None:
            text, components = view.hand(seat, what)
            await respond_to(bot, event, text + "\n不能选这几张，请重新选。", components, update=True)
            return
    else:
        index = None if what == "pass" else int(what)
    label = "过" if index is None else option_labels(table.rule, options, tiles_chinese)[index] or options[index].action.name
    async def reply():
        async with view.locks[seat]: # 回应之前不能修改这条消息
            await respond_to(bot, event, f"你选择了：{label}", update=True)
    await asyncio.gather(reply(), table.answer(seat, index))
    if index is None: # 没有事情发生，不会再更新手牌，要在这里去掉边框
        await view.refresh(seat)

async def in_discord_table(event: GuildMessageCreateEvent) -> bool:
    return any(user.user_id == event.author.id and isinstance(user, DiscordUser) and table.begun for user, table in Table.seated.items())
look = on_message(rule=in_discord_table, priority=-1, block=False)
@look.handle()
async def on_look(event: GuildMessageCreateEvent, this: Matcher, group: Group = Depends(getGroup), user: User = Depends(getUser)):
    """对局中在频道里说「看」重发图，说「文字」看文字版。"""
    table, text = Table.seated.get(user), event.content.strip()
    if table is None or not isinstance(view := table.view, DiscordView) or view.channel != group or text not in PICTURE_WORDS | TEXT_WORDS:
        return
    this.stop_propagation()
    if text in PICTURE_WORDS:
        view.update(renew=True)
    else:
        await view.post(board_text(table.game, table.names))

async def slash_reply(bot: Bot, event: InteractionCreateEvent, text: str):
    await respond_to(bot, event, to_discord(text))

@matcher.handle_sub_command("maj", "begin", parameterless=[Depends(requireNoDM)])
async def on_begin(bot: Bot, event: InteractionCreateEvent, rule: CommandOption[str | None], options: CommandOption[str | None],
        group: Group = Depends(getGroup), user: User = Depends(getUser)):
    try:
        table = Table.create(user, group, *parse_settings(f"{rule or ''} {options or ''}", config.default, {}), DiscordView)
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    view: DiscordView = table.view # type: ignore
    await respond_to(bot, event, room_text(table), view.room_components(), hidden=False)
    if message := await attempt(bot.get_origin_interaction_response(application_id=event.application_id, interaction_token=event.token)):
        view.message_id = message.id

@matcher.handle_sub_command("maj", "join")
async def on_join(bot: Bot, event: InteractionCreateEvent, room: CommandOption[int], group: Group = Depends(getGroup), user: User = Depends(getUser)):
    table = Table.tables.get(room)
    try:
        if table is None:
            raise TableError("没有这个房间。")
        table.join(user, group)
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await slash_reply(bot, event, f"已加入{room}号房间。")
    await table.view.room()
@matcher.handle_sub_command("maj", "quit")
async def on_quit(bot: Bot, event: InteractionCreateEvent, user: User = Depends(getUser)):
    try:
        table = table_of(user)
        table.quit(user)
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await slash_reply(bot, event, "已退出房间。")
    await table.view.room()
@matcher.handle_sub_command("maj", "confirm")
async def on_confirm(bot: Bot, event: InteractionCreateEvent, user: User = Depends(getUser)):
    try:
        table = table_of(user)
        table.toggle_ready(user)
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await slash_reply(bot, event, "已准备。" if table.players[table.seat_of(user)].ready else "已取消准备。")
    await table.view.changed() # type: ignore
@matcher.handle_sub_command("maj", "option")
async def on_option(bot: Bot, event: InteractionCreateEvent, content: CommandOption[str | None], user: User = Depends(getUser)):
    try:
        table = table_of(user)
        if not content:
            await slash_reply(bot, event, f"规则：{table.rule.name}\n{options_text(table.rule)}")
            return
        table.set_rule(*parse_settings(content, table.rule_name, table.chosen))
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await slash_reply(bot, event, "已修改，所有人需要重新准备。")
    await table.view.room()
@matcher.handle_sub_command("maj", "addai")
async def on_addai(bot: Bot, event: InteractionCreateEvent, count: CommandOption[int | None], kind: CommandOption[str | None],
        user: User = Depends(getUser)):
    try:
        table = table_of(user)
        table.set_ai(*parse_ai(f"{'' if count is None else count} {kind or ''}", table))
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await slash_reply(bot, event, "已修改。")
    await table.view.changed() # type: ignore
@matcher.handle_sub_command("maj", "end")
async def on_end(bot: Bot, event: InteractionCreateEvent, user: User = Depends(getUser)):
    try:
        table = table_of(user)
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await slash_reply(bot, event, "已中止。")
    await end_table(table, user)
@matcher.handle_sub_command("maj", "hand")
async def on_hand(bot: Bot, event: InteractionCreateEvent, user: User = Depends(getUser)):
    try:
        table = table_of(user)
        if not table.begun:
            raise TableError("对局还没有开始。")
    except ERRORS as e:
        await slash_reply(bot, event, str(e))
        return
    await table.view.open_hand(bot, event, table.seat_of(user)) # type: ignore
@matcher.handle_sub_command("maj", "preset")
async def on_preset(bot: Bot, event: InteractionCreateEvent, content: CommandOption[str | None], user: User = Depends(getUser)):
    try:
        table = table_of(user)
        reply = set_preset(table, user, content or "")
    except ERRORS as e:
        reply = str(e)
        await slash_reply(bot, event, reply)
        return
    await slash_reply(bot, event, reply)
    await apply_mute(table, table.seat_of(user))
    await table.view.refresh(table.seat_of(user)) # type: ignore
@matcher.handle_sub_command("maj", "hint")
async def on_hint(bot: Bot, event: InteractionCreateEvent, content: CommandOption[str | None], user: User = Depends(getUser)):
    await slash_reply(bot, event, change_hint(user, content or ""))
    if (table := Table.seated.get(user)) and table.begun:
        await table.view.refresh(table.seat_of(user)) # type: ignore
@matcher.handle_sub_command("maj", "rule")
async def on_rule(bot: Bot, event: InteractionCreateEvent, rule: CommandOption[str | None]):
    await slash_reply(bot, event, rule_text(rule or ""))
@matcher.handle_sub_command("maj", "stats")
async def on_stats(bot: Bot, event: InteractionCreateEvent, rule: CommandOption[str | None], user: User = Depends(getUser)):
    await slash_reply(bot, event, stats_text(user, rule or ""))

# ---- 重启之后继续 ----
@get_driver().on_bot_connect
async def resume(bot: Bot):
    """机器人关闭时没有打完的对局，在对应的平台连上之后继续。"""
    qq = isinstance(bot, QQBot)
    for path in saved_tables(qq):
        if int(path.stem) in Table.tables:
            continue
        try:
            table = Table.restore(path, QQView if qq else DiscordView)
        except Exception as e:
            logger.opt(exception=e).error(f"麻将存档 {path.name} 不能继续，已改名为 .bad。规则文件改过之后，旧的对局不能继续。")
            path.rename(path.with_suffix(".bad"))
            continue
        text = "机器人重新启动了，继续之前的麻将对局。"
        if isinstance(table.view, QQView):
            for p in table.humans:
                chatroom.enter(table.view.chat, p.user) # type: ignore
            await table.view.send_all(text)
        else:
            await table.view.post(text) # type: ignore
        table.run()
