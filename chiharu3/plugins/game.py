# mypy: disable-error-code="typeddict-item"
from typing import Tuple, Any, NoReturn, TypeAlias, Callable, ParamSpec
from pydantic.dataclasses import dataclass
from pydantic import ConfigDict
from collections.abc import Awaitable
import asyncio, json, random
from nonebot.params import Depends, CommandArg
from nonebot.typing import T_State
from nonebot import on_message, on_notice
from nonebot.adapters import Bot, Event, Message, MessageSegment
from nonebot.adapters.discord import on_slash_command, CommandOption
from nonebot.adapters.discord import MessageSegment as DiscordSegment
from nonebot.adapters.discord.api import SubCommandOption, SubCommandGroupOption, Button, ButtonStyle, ActionRow
from nonebot.adapters.discord.api import AnyCommandOption, OptionChoice, StringOption, BooleanOption, IntegerOption, NumberOption
from nonebot.adapters.discord.event import MessageComponentInteractionEvent, InteractionCreateEvent
from nonebot.matcher import Matcher
from .helper.helper import rel, getGroup, getUser, isDM, Group, DiscordGroup, User, DiscordUser, requireNoDM
from .helper.buttons import JOIN, NO, START, legend, run_later, send_with_buttons
from .helper.buttons import Button as QQButton
from .helper.maj_config import config as maj_config
from .helper.platform import qq_command, not_command, mention, send_to, send_private, is_group_admin, is_superuser

# example usage for GameSameGroup:
# xiangqi = GameSameGroup('xiangqi', "象棋", (2, 2)) # need to register into this file
#
# @xiangqi.begin
#
# @xiangqi.start()
# async def chess_begin_complete(data: Annotated[GameData, xiangqi.data], yilaizhuru):
#     # data: {'players': [user], 'game': GameSameGroup instance, 'args': [args], 'anything': anything}
#     #开始游戏
#     #data['board'] = board
#
# 同一个游戏在两个平台上的入口：
#   Discord：/play xiangqi begin|end，用按钮参加、开始、关闭
#   QQ：-play.xiangqi.begin 创建或加入，-play.xiangqi.confirm 开始，-play.xiangqi.end 结束，
#       也可以点邀请消息上的表情回应
#
# @xiangqi.process()
# async def chess_process(data: GameData=xiangqi.data,
#        delete_func: DeleteFunc=xiangqi.delete_func, yilaizhuru):
#     pass

allGames: tuple[tuple[str, str],...] = \
    (('xiangqi', "象棋"),
     ('bw', "黑白棋"),
     ('cacason', "卡卡颂"),
     ('splendor2', "璀璨宝石：对决"),
     ('yahtzee', "快艇骰子"),
     ('snakebird', "蛇鸟"))
# Discord 上 begin 的参数，按顺序用空格连接后放进 GameData.args
beginOptions: dict[str, list[AnyCommandOption]] = {
    'snakebird': [StringOption(name="level",
        description="关卡号，0~45、*1~*6 或 final",
        required=True)],
}
# begin 和 end 以外的子指令
extraCommands: dict[str, list[SubCommandOption]] = {
    'snakebird': [SubCommandOption(name="check",
        description="查看自己已通过的关卡")],
    'yahtzee': [SubCommandOption(name="addai",
            description="给等待开始的对局添加AI"),
        SubCommandOption(name="aishow",
            description="AI表演，仅限管理员使用",
            options=[NumberOption(name="interval",
                description="操作间隔秒数，默认为4，不小于1",
                required=False)])],
}
allDMGames: tuple[tuple[str, str],...] = ()
# 麻将有自己的房间和指令，处理在 maj.py 里，每条的说明与 QQ 的同名指令相同
maj_rule = StringOption(name="rule",
    description=f"规则名，默认为{maj_config.default}",
    choices=[OptionChoice(name=name, value=name) for name in maj_config.names],
    required=False)
majCommands: list[SubCommandOption] = [
    SubCommandOption(name="begin",
        description="创建麻将房间",
        options=[maj_rule,
            StringOption(name="options",
                description="和默认不同的选项，如 花牌=关 起和=1",
                required=False)]),
    SubCommandOption(name="join",
        description="加入麻将房间",
        options=[IntegerOption(name="room",
            description="房间号",
            required=True)]),
    SubCommandOption(name="quit",
        description="退出未开始的房间"),
    SubCommandOption(name="confirm",
        description="改变准备状态，全员准备则开始游戏"),
    SubCommandOption(name="option",
        description="查看或修改房间的规则和选项",
        options=[StringOption(name="content",
            description="如 日麻 食断=关，不填则查看",
            required=False)]),
    SubCommandOption(name="addai",
        description="添加电脑玩家",
        options=[IntegerOption(name="count",
            description="人数，默认补满，负数为去掉",
            required=False), StringOption(name="kind",
            description="打法，默认摸什么打什么；简单是按牌理打，只有日麻能用",
            choices=[OptionChoice(name="简单", value="简单")],
            required=False)]),
    SubCommandOption(name="end",
        description="中止麻将对局"),
    SubCommandOption(name="hand",
        description="重新显示自己的手牌和按钮，只有自己能看见"),
    SubCommandOption(name="preset",
        description="鸣牌预设：只询问预计要鸣的牌",
        options=[StringOption(name="content",
            description="如 碰5m 吃3m(24)、direct、none（开关鸣牌）、off，不填则查看",
            required=False)]),
    SubCommandOption(name="hint",
        description="开关听牌提示：打哪些牌能听牌、听什么、各剩几张",
        options=[StringOption(name="content",
            description="on 或 off，不填则切换",
            required=False)]),
    SubCommandOption(name="rule",
        description="查看可选的规则、选项和番种",
        options=[maj_rule]),
    SubCommandOption(name="stats",
        description="查看自己的麻将统计",
        options=[maj_rule]),
]
options: list[AnyCommandOption] = [
        SubCommandGroupOption(name=name,
            description=des,
            options=[
                SubCommandOption(name="begin",
                    description=f"开始{des}",
                    options=beginOptions.get(name)),
                SubCommandOption(name="end",
                    description=f"中止{des}"),
                *extraCommands.get(name, [])
            ]) for name, des in allGames
    ]
options += [
        SubCommandGroupOption(name=name,
            description=des,
            options=[
                SubCommandOption(name="open",
                    description=f"创建{des}房间",
                    options=[
                        StringOption(name="type",
                            description="房间类型，默认为空",
                            required=False),
                        StringOption(name="password",
                            description="不输入密码以建立公开房间，输入密码可建立非公开房间",
                            required=False)]),
                SubCommandOption(name="attend",
                    description=f"加入{des}房间",
                    options=[
                        IntegerOption(name="id",
                            description="房间号",
                            required=True),
                        StringOption(name="password",
                            description="密码",
                            required=False)]),
                SubCommandOption(name="confirm",
                    description=f"改变准备状态。如果全员均准备则自动开始游戏"),
                SubCommandOption(name="quit",
                    description=f"退出{des}房间")
            ]) for name, des in allDMGames
    ]
options.append(SubCommandGroupOption(name="maj",
    description="麻将",
    options=majCommands))
matcher = on_slash_command(name="play",
    description="开始游戏",
    options=options)

@dataclass(config=ConfigDict(arbitrary_types_allowed=True))
class GameData:
    players: list[User]
    gamename: str
    toBegin: bool = False
    message_id: int = -1
    args: str = "" # 创建对局的人在 begin 后面写的参数
    panel: Any = None # QQ 上邀请消息的按钮
DeleteFunc: TypeAlias = Callable[[], Awaitable[NoReturn]]
# 对局中的普通消息。指令不算，否则 -play.xxx.end 之类也会被当成走子
matcher_message = on_message(rule=not_command)
click = on_notice()

def beginArgs(event: InteractionCreateEvent) -> str:
    "/play xxx begin 后面的参数"
    group = event.data.options[0]
    return " ".join(str(option.value) for option in group.options[0].options or [])

P = ParamSpec('P')
class GameSameGroup:
    # @classmethod
    # def __get_pydantic_core_schema__(cls)
    all_games: 'dict[str, GameSameGroup]' = {}
    # group: {'players': [User], 'gamename': GameSameGroup name, 'anything': anything}
    uncomplete: 'dict[Group, GameData]' = {}
    center: 'dict[Group, GameData]' = {}
    def __init__(self, name: str, name_zh: str, player: Tuple[int, int],
                 type_gamedata: type[GameData], allow_private: bool=False,
                 qq_hint: str="", qq_args: str=""):
        """qq_hint: 在 QQ 上创建对局后附加的提示。
        qq_args: begin 的参数说明，参数内容在 data.args 里。"""
        self.name = name
        self.all_games[self.name] = self
        self.name_zh = name_zh
        self.begin_player = player
        self.getMessage: Callable = lambda: None
        self.messageHandle: Callable = lambda: None
        self.allow_private = allow_private
        self.GameDataType = type_gamedata
        self.qq_hint = qq_hint
        self.qq_args = qq_args
    @classmethod
    def get(cls, name: str):
        return cls.all_games[name]

    async def get_event_data(self, channel: Group=Depends(getGroup)):
        data = self.uncomplete.get(channel) or self.center.get(channel)
        if data and data.gamename == self.name:
            return data
    @property
    def data(self):
        return Depends(self.get_event_data)
    async def get_delete_func(self, channel: Group=Depends(getGroup)):
        async def _h():
            self.center.pop(channel, None)
        return _h
    @property
    def delete_func(self):
        return Depends(self.get_delete_func)
    async def checkInGroup(self, matcher: Matcher, group: Group=Depends(getGroup)):
        if group not in self.center or self.center[group].gamename != self.name:
            matcher.skip()

    async def checkToBegin(self, group: Group, bot: Bot) -> bool:
        "True表示成功开始游戏"
        if group not in self.uncomplete:
            return False
        if self.uncomplete[group].gamename != self.name:
            return False
        n = len(self.uncomplete[group].players)
        if n >= self.begin_player[1]:
            if n > self.begin_player[1]:
                await send_to(bot, group, "因同步原因，参与游戏人数已超过上限，最后点击按钮的玩家无法参与对局。")
            self.uncomplete[group].players = self.uncomplete[group].players[:self.begin_player[1]]
            self.uncomplete[group].toBegin = True
            return True
        return False
    def checkBegin(self, matcher: Matcher):
        for group, data in self.uncomplete.items():
            if data.gamename != self.name:
                continue
            if data.toBegin:
                data.toBegin = False
                break
        else:
            matcher.skip()
        self.uncomplete.pop(group)
        self.center[group] = data
    @classmethod
    async def delete(cls, bot: Bot, user: User, group: Group, is_admin: bool=False):
        if group in cls.center:
            if user in cls.center[group].players or is_admin:
                cls.center.pop(group)
                return True
        elif group in cls.uncomplete:
            if user in cls.uncomplete[group].players or is_admin:
                message_id = cls.uncomplete[group].message_id
                if isinstance(group, DiscordGroup):
                    try:
                        await bot.delete_message(channel_id=group.channel_id, message_id=message_id)
                    except Exception:
                        pass
                cls.uncomplete.pop(group)
                return True
        return False

    def begin_message(self):
        def deco(f: Callable[P, str | Message | MessageSegment | Awaitable[str | Message | MessageSegment]]):
            self.getMessage = f
            return f
        return deco
    def begin_message_handle(self):
        def deco_handle(f: Callable):
            self.messageHandle = f
            return f
        return deco_handle
    def start(self):
        async def onBegin(bot: Bot, event: InteractionCreateEvent, state: T_State, group: Group=Depends(getGroup), user: User=Depends(getUser)):
            if group in self.uncomplete:
                await matcher.send_response("本群已有对局邀请！")
                matcher.skip()
            if group in self.center:
                await matcher.send_response("本群已有对局！")
                matcher.skip()
            self.uncomplete[group] = self.GameDataType(players=[user], gamename=self.name, args=beginArgs(event))
            if await self.checkToBegin(group, bot):
                return # 单人游戏，不需要邀请
            labels = f"## {self.name_zh}游戏对局\n"
            if self.begin_player[0] == self.begin_player[1]:
                labels += f"游戏人数：{self.begin_player[0]}"
            else:
                labels += f"游戏人数：{self.begin_player[0]}~{self.begin_player[1]}"
            buttons = DiscordSegment.component(
                ActionRow(components=[
                    Button(label='参加',
                        custom_id='attend',
                        style=ButtonStyle.Primary),
                    Button(label='立即开始',
                        custom_id='begin',
                        style=ButtonStyle.Success),
                    Button(label='关闭',
                        custom_id='close',
                        style=ButtonStyle.Danger)]))
            state["labels"] = labels
            state["buttons"] = buttons
        async def onBegin2(state: T_State, group: Group=Depends(getGroup), middle: Any | None=Depends(self.getMessage)):
            if "labels" not in state:
                return
            labels = state["labels"]
            buttons = state["buttons"]
            if middle is None:
                await matcher.send_response(labels + buttons)
            else:
                await matcher.send_response(labels + middle + buttons)
            msg = await matcher.get_response()
            self.uncomplete[group].message_id = msg.id
        pml = [Depends(onBegin, use_cache=False),
               Depends(onBegin2, use_cache=False),
               Depends(self.checkBegin)]
        if not self.allow_private:
            pml = [Depends(requireNoDM)] + pml
        f1 = matcher.handle_sub_command(self.name, 'begin',
                parameterless=pml)
        f2 = click.handle([Depends(checkClick),
                           Depends(self.messageHandle),
                           Depends(self.checkBegin)])
        single = self.begin_player[1] == 1
        qq_begin = qq_command(f"play.{self.name}.begin", args=self.qq_args,
            des=f"开始{self.name_zh}" if single else f"创建或加入{self.name_zh}对局")
        pml = [Depends(self.onQQBegin)] if self.allow_private else [Depends(requireNoDM), Depends(self.onQQBegin)]
        f3 = qq_begin.handle(pml)
        if single:
            return lambda f: f3(f2(f1(f)))
        qq_confirm = qq_command(f"play.{self.name}.confirm", des="人数足够时开始对局")
        f4 = qq_confirm.handle([Depends(self.onQQConfirm)])
        return lambda f: f4(f3(f2(f1(f))))

    def moveToCenter(self, group: Group):
        self.center[group] = self.uncomplete.pop(group)
    def inviteButtons(self, bot: Bot, group: Group, data: GameData, everything: bool=False) -> list[QQButton]:
        """QQ 上邀请消息的按钮。everything: 包括人数足够后才会出现的。"""
        least, most = self.begin_player
        async def leave(user: User):
            if user not in data.players:
                return
            data.players.remove(user)
            n = len(data.players)
            if n == 0:
                self.uncomplete.pop(group)
                await send_to(bot, group, f"玩家{user.name}已退出，{self.name_zh}对局邀请已关闭。")
                return
            if data.panel is not None:
                run_later(data.panel.set_buttons(self.inviteButtons(bot, group, data)))
            await send_to(bot, group, f"玩家{user.name}已退出，{self.name_zh}目前{n}人。")
        buttons = [QQButton(JOIN, "参加（取消则退出）", lambda user, admin: user not in data.players,
            f"-play.{self.name}.begin", on_remove=leave, once=False)]
        if least < most and (everything or len(data.players) >= least):
            buttons.append(QQButton(START, "开始", lambda user, admin: user in data.players,
                f"-play.{self.name}.confirm", once=False))
        buttons.append(QQButton(NO, "关闭", lambda user, admin: user in data.players or admin,
            f"-play.{self.name}.end", once=False))
        return buttons
    async def onQQBegin(self, bot: Bot, matcher: Matcher, msg: Message=CommandArg(),
            group: Group=Depends(getGroup), user: User=Depends(getUser)):
        "正常返回表示开始游戏"
        least, most = self.begin_player
        if group in self.center:
            await matcher.send("本群已有本游戏进行中" if self.center[group].gamename == self.name else "本群已有对局！")
            matcher.skip()
        if group not in self.uncomplete:
            self.uncomplete[group] = self.GameDataType(players=[user], gamename=self.name,
                args=msg.extract_plain_text().strip())
            hint = self.qq_hint
        elif self.uncomplete[group].gamename != self.name:
            await matcher.send("本群已有对局邀请！")
            matcher.skip()
        elif user in self.uncomplete[group].players:
            await matcher.send("您已参加本游戏匹配，请耐心等待")
            matcher.skip()
        else:
            self.uncomplete[group].players.append(user)
            hint = ""
        data = self.uncomplete[group]
        n = len(data.players)
        if n >= most:
            self.moveToCenter(group)
            return
        text = f"玩家{user.name}已参与匹配，{self.name_zh}目前{n}人，"
        if n < least:
            text += f"还需{least - n}人，使用-play.{self.name}.begin加入。"
        else:
            text += f"可使用-play.{self.name}.begin加入，至多{most}人；人数足够，可使用-play.{self.name}.confirm开始比赛。"
        text += hint
        buttons = self.inviteButtons(bot, group, data)
        if n == 1:
            data.panel = await send_with_buttons(bot, group, matcher.send, text, buttons,
                lambda: self.uncomplete.get(group) is data,
                legend(self.inviteButtons(bot, group, data, True)))
        else:
            if data.panel is not None:
                run_later(data.panel.set_buttons(buttons))
            await matcher.send(text)
        matcher.skip()
    async def onQQConfirm(self, matcher: Matcher, group: Group=Depends(getGroup), user: User=Depends(getUser)):
        "正常返回表示开始游戏"
        data = self.uncomplete.get(group)
        if data is None or data.gamename != self.name:
            await matcher.send(f"没有等待开始的对局，使用-play.{self.name}.begin创建。")
            matcher.skip()
        if user not in data.players:
            await matcher.send("您不在对局中，无法启动游戏！")
            matcher.skip()
        if len(data.players) < self.begin_player[0]:
            await matcher.send("匹配人数未达下限，请耐心等待")
            matcher.skip()
        self.moveToCenter(group)

    def process(self):
        @matcher.handle_sub_command(self.name, 'end')
        async def play_end(bot: Bot, group: Group=Depends(getGroup), user: User=Depends(getUser)):
            # if not event.guild_id:
            #     await matcher.send_response("无法结束！")
            #     return
            # member = await bot.get_guild_member(guild_id=event.guild_id, user_id=user.user_id)
            # if not member.permissions:
            #     await matcher.send_response("无法结束！")
            #     return
            # member.permissions & (1 << 3)
            if await GameSameGroup.delete(bot, user, group, False):
                await matcher.send_response("对局已结束。")
            else:
                await matcher.send_response("无法结束！")

        qq_end = qq_command(f"play.{self.name}.end", des="结束对局，对局玩家或群管理员可用")
        @qq_end.handle()
        async def qq_play_end(bot: Bot, event: Event, group: Group=Depends(getGroup), user: User=Depends(getUser)):
            data = self.uncomplete.get(group) or self.center.get(group)
            if data is None or data.gamename != self.name:
                await qq_end.send("本群没有本游戏的对局。")
            elif await GameSameGroup.delete(bot, user, group, is_group_admin(event) or is_superuser(user)):
                await qq_end.send("对局已结束。")
            else:
                await qq_end.send("您不在对局中，无法结束！")

        return matcher_message.handle([Depends(self.checkInGroup)])
    def open_data(self, qq):
        try:
            with open(rel(f'games/user_data/{qq}.json'), encoding='utf-8') as f:
                data = json.load(f)
                if self.name not in data:
                    return {}
                return data[self.name]
        except FileNotFoundError:
            return {}
    def save_data(self, qq, data_given):
        try:
            with open(rel(f'games/user_data/{qq}.json'), encoding='utf-8') as f:
                data = json.load(f)
        except FileNotFoundError:
            data = {}
        data[self.name] = data_given
        with open(rel(f'games/user_data/{qq}.json'), 'w', encoding='utf-8') as f:
            f.write(json.dumps(data, ensure_ascii=False,
                               indent=4, separators=(',', ': ')))

async def checkClick(bot: Bot, matcher: Matcher, event: MessageComponentInteractionEvent,
        state: T_State, group: Group=Depends(getGroup), user: User=Depends(getUser)):
    if group not in GameSameGroup.uncomplete:
        matcher.skip()
    if event.message.id != GameSameGroup.uncomplete[group].message_id:
        matcher.skip()
    button = event.data.custom_id
    game: GameSameGroup = GameSameGroup.get(GameSameGroup.uncomplete[group].gamename)
    if button == "attend":
        if user in GameSameGroup.uncomplete[group].players:
            await click.send(mention(user) + "已在对局中！")
            matcher.skip()
        GameSameGroup.uncomplete[group].players.append(user)
        message_id = GameSameGroup.uncomplete[group].message_id
        await click.send(mention(user) + "已成功加入对局！")
        if await game.checkToBegin(group, bot):
            await bot.delete_message(channel_id=group.channel_id, message_id=message_id)
        else:
            matcher.skip()
    elif button == "begin":
        if user not in GameSameGroup.uncomplete[group].players:
            await click.send(mention(user) + "不在对局中，无法启动游戏！")
            matcher.skip()
        if len(GameSameGroup.uncomplete[group].players) < game.begin_player[0]:
            await click.send("匹配人数未达下限，请耐心等待！")
            matcher.skip()
        message_id = GameSameGroup.uncomplete[group].message_id
        await bot.delete_message(channel_id=group.channel_id, message_id=message_id)
        GameSameGroup.uncomplete[group].toBegin = True
    elif button == "close":
        if await GameSameGroup.delete(bot, user, group, False):
            await click.send(mention(user) + "已删除对局。")
        else:
            await click.send(mention(user) + "不在对局中，无法删除！")
        matcher.skip()
    state["button_id"] = button

@dataclass
class TRoomPrivate:
    players: list[User]
    begin: bool
    public: bool
    id: int
    type: str
    gamename: str
    password: str | None
    # 每名玩家所在的位置，以及 Discord 上显示房间状态的消息 id（QQ 不能编辑消息，为 None）
    begin_message_ids: dict[User, tuple[Group, int | None]]

class GamePrivate:
    center: dict[int, TRoomPrivate] = {}
    players_status: dict[User, tuple[bool, TRoomPrivate]] = {}  # qq: [bool: ready, room]
    def __init__(self, name: str, name_zh: str, player: Tuple[int, int], allow_group_live: bool = True):
        self.allow_group_live = allow_group_live
        self.name = name
        self.name_zh = name_zh
        self.begin_player = player
        self.types: dict[str, tuple[int, int]] = {'': player}
    def set_types(self, types: dict[str, tuple[int, int]]):
        self.types = types
    def get_event_data(self, user: User=Depends(getUser)):
        data = self.players_status.get(user)
        if data:
            return data[1]
    @property
    def data(self):
        return Depends(self.get_event_data)
    def get_delete_func(self, user: User=Depends(getUser)):
        async def _h():
            room = self.get_event_data(user)
            if room:
                self.end_room(room)
        return _h
    @property
    def delete_func(self):
        return Depends(self.get_delete_func)
    async def checkInGame(self, event: Event, matcher: Matcher, user: User=Depends(getUser)):
        room = self.get_event_data(user)
        if not isDM(event) or room is None or not room.begin or room.gamename != self.name:
            matcher.skip()

    # 下面几个函数是两个平台共用的房间操作。返回字符串表示失败原因
    def openRoom(self, user: User, group: Group, type: str, password: str | None) -> TRoomPrivate | str:
        if type not in self.types:
            return '未发现此分类，支持分类：\n' + '，'.join(self.types)
        if user in self.players_status:
            return '不能同时进行两个同一游戏'
        if password and not password.isalnum():
            return '密码只能包含字母与数字！'
        prefix = 100
        while not (r := [i for i in range(prefix, prefix + 100) if i not in self.center]):
            prefix += 100
        room_id = random.choice(r)
        room = self.center[room_id] = TRoomPrivate(
            players = [user], public = not password, type = type,
            gamename = self.name, id = room_id, password = password or None,
            begin_message_ids = {user: (group, None)}, begin = False)
        self.players_status[user] = (False, room)
        return room
    def attendRoom(self, user: User, group: Group, id: int, password: str | None) -> TRoomPrivate | str:
        room = self.center.get(id)
        if room is None or room.gamename != self.name or not isinstance(user, type(room.players[0])):
            return '未发现此房间'
        if user in self.players_status:
            return '不能同时进行两个同一游戏'
        if room.begin:
            return '此房间对战已开始'
        if not room.public and not password:
            return '此房间为非公开房间，请输入密码'
        if not room.public and password != room.password:
            return '密码错误！'
        if len(room.players) == self.types[room.type][1]:
            return '房间已满！'
        room.players.append(user)
        room.begin_message_ids[user] = (group, None)
        self.players_status[user] = (False, room)
        return room
    async def quitRoom(self, user: User, bot: Bot) -> str:
        if user not in self.players_status or (room := self.players_status[user][1]).begin:
            return "只有在未开始游戏的房间内时才可以退出"
        if len(room.players) == 1:
            self.end_room(room)
            return "已退出房间。房间已关闭。"
        room.players.remove(user)
        self.players_status.pop(user)
        group, msg_id = room.begin_message_ids.pop(user)
        if isinstance(group, DiscordGroup) and msg_id is not None:
            await bot.delete_message(channel_id=group.channel_id, message_id=msg_id)
        await self.update_room_status(room, bot)
        return "已退出房间。"
    async def confirmRoom(self, user: User, bot: Bot, matcher: Matcher):
        "正常返回表示开始游戏"
        if user not in self.players_status or self.players_status[user][1].begin:
            await matcher.send("只有在未开始游戏的房间内时才可以准备")
            matcher.skip()
        before, room = self.players_status[user]
        self.players_status[user] = (not before, room)
        await matcher.send("已取消准备。" if before else "已准备。")
        await self.update_room_status(room, bot)
        if len(room.players) < self.types[room.type][0] or not all(self.players_status[u][0] for u in room.players):
            matcher.skip()
        room.begin = True

    def open(self):
        async def onOpen(type: CommandOption[str | None], password: CommandOption[str | None],
                group: Group=Depends(getGroup), user: User=Depends(getUser)):
            room = self.openRoom(user, group, type or "", password)
            if isinstance(room, str):
                await matcher.send_response(room)
                matcher.skip()
            await self.show_room(room, user, group)
        return matcher.handle_sub_command(self.name, "open", parameterless=[Depends(onOpen)])
    def attend(self):
        @matcher.handle_sub_command(self.name, "quit")
        async def onQuit(bot: Bot, user: User=Depends(getUser)):
            await matcher.send_response(await self.quitRoom(user, bot))

        async def onAttend(bot: Bot, id: CommandOption[int], password: CommandOption[str | None],
                group: Group=Depends(getGroup), user: User=Depends(getUser)):
            # 加入房间
            room = self.attendRoom(user, group, id, password)
            if isinstance(room, str):
                await matcher.send_response(room)
                matcher.skip()
            await self.show_room(room, user, group)
            await self.update_room_status(room, bot, but=user)
        self.qq_room_commands()
        return matcher.handle_sub_command(self.name, "attend", parameterless=[Depends(onAttend)])
    def qq_room_commands(self):
        qq_begin = qq_command(f"play.{self.name}.begin", args="[类型] [public | private 密码] 或 房间号 [密码]",
            des=f"创建或加入{self.name_zh}房间",
            doc=f"例：-play.{self.name}.begin：创建公开房间。\n"
                f"-play.{self.name}.begin private 1234：创建密码为1234的房间。\n"
                f"-play.{self.name}.begin 100 1234：用密码1234加入房间100。")
        qq_quit = qq_command(f"play.{self.name}.quit", des="退出未开始的房间")
        @qq_begin.handle()
        async def onQQBegin(bot: Bot, msg: Message=CommandArg(),
                group: Group=Depends(getGroup), user: User=Depends(getUser)):
            args = msg.extract_plain_text().split()
            if args and args[0].isdigit() and args[0] not in self.types:
                room = self.attendRoom(user, group, int(args[0]), args[1] if len(args) > 1 else None)
            else:
                type = args.pop(0) if args and args[0] not in ("public", "private") else ""
                password = None
                if args and args[0] == "private":
                    if len(args) != 2:
                        await qq_begin.finish("请输入密码，如private 1234")
                    password = args[1]
                elif args and args != ["public"]:
                    await qq_begin.finish(f"参数错误！使用-help play.{self.name}.begin查看帮助。")
                room = self.openRoom(user, group, type, password)
            if isinstance(room, str):
                await qq_begin.finish(room)
            await self.update_room_status(room, bot)
        @qq_quit.handle()
        async def onQQQuit(bot: Bot, user: User=Depends(getUser)):
            await qq_quit.send(await self.quitRoom(user, bot))
    def start(self):
        qq_confirm = qq_command(f"play.{self.name}.confirm", des="改变准备状态，全员准备则开始游戏")
        f1 = matcher.handle_sub_command(self.name, "confirm", parameterless=[Depends(self.onConfirm)])
        f2 = qq_confirm.handle([Depends(self.onConfirm)])
        return lambda f: f2(f1(f))
    async def onConfirm(self, bot: Bot, matcher: Matcher, user: User=Depends(getUser)):
        await self.confirmRoom(user, bot, matcher)
    def process(self):
        return matcher_message.handle([Depends(self.checkInGame)])
    def end_room(self, room: TRoomPrivate):
        for p in room.players:
            self.players_status.pop(p)
        room_id = room.id
        if room_id in self.center:
            self.center.pop(room_id)
    def get_room_status(self, room: TRoomPrivate):
        rich = isinstance(room.players[0], DiscordUser)
        bold = (lambda s: f"**{s}**") if rich else (lambda s: s)
        labels = ("## " if rich else "") + f"{self.name_zh}游戏对局"
        if room.type != "":
            labels += " 类型：" + room.type
        labels += f"\n    房间号 {room.id}"
        labels += "   " + bold("公开" if room.public else "非公开") + "\n"
        least, most = self.types[room.type]
        labels += f"游戏人数：{least}" if least == most else f"游戏人数：{least}~{most}"
        full = len(room.players) == most
        labels += ('  ' + bold('已满') if full else '')
        labels += '\n* ' + "\n* ".join(u.name + ("，" + bold("已准备") if self.players_status[u][0] else "") for u in room.players)
        return labels
    async def show_room(self, room: TRoomPrivate, user: User, group: Group):
        "回复 Discord 指令，并记住这条消息以便之后更新"
        await matcher.send_response(self.get_room_status(room))
        room.begin_message_ids[user] = (group, (await matcher.get_response()).id)
    async def update_room_status(self, room: TRoomPrivate, bot: Bot, but: User | None = None):
        msg = self.get_room_status(room)
        places = {place for u, place in room.begin_message_ids.items() if u != but}
        await asyncio.gather(*(
            send_to(bot, group, msg) if msg_id is None else
            bot.edit_message(channel_id=group.id, message_id=msg_id, content=msg)
            for group, msg_id in places))
    async def send(self, bot: Bot, room: TRoomPrivate, msg: str | Message | MessageSegment):
        await asyncio.gather(*(send_to(bot, group, msg)
                for group in {group for group, _ in room.begin_message_ids.values()}))
    async def send_private(self, bot: Bot, room: TRoomPrivate, player: User, msg: str | Message | MessageSegment):
        if player not in room.begin_message_ids:
            return
        group = room.begin_message_ids[player][0]
        if isinstance(player, DiscordUser):
            await send_to(bot, group, msg)
        else:
            await send_private(bot, player, msg, group)
