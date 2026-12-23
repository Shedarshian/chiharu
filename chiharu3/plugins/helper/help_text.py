"""-help 里各组指令的说明，和 -game 的游戏大厅文本。要改文字只改这个文件。

有 chiharu1 旧文本的直接沿用，指令名换成了新的。标着 TODO 的是还没有文本、暂时用占位符的地方。
文本里的指令按 QQ 的写法写，Discord 上显示时自动换成斜杠指令，如 -play.bw.begin 变成 /play bw begin。
单条指令的说明在各自的 qq_command(...) 里。
"""
from typing import NamedTuple

class HelpGroup(NamedTuple):
    short_des: str              # 在上一级列表里显示的一行说明
    des: str = ""               # -help 组名 时显示在最前面的说明，不填则与 short_des 相同
    parents: tuple[str, ...] = () # 除了按指令名的上一级，还显示在哪些组里
    hide_in_parent: bool = False # 不在按指令名的上一级里显示
    order: int = 0              # 在上一级列表里的顺序，小的在前

PLACEHOLDER = "（占位文本，待填写）"

def game(short_des: str, des: str = "") -> HelpGroup:
    return HelpGroup(short_des, des, parents=("game", "play"), hide_in_parent=True)

help_groups: dict[str, HelpGroup] = {
    "": HelpGroup("", "指令："),
    "game": HelpGroup("\U0001F6AA七海千春游戏大厅\U0001F6AA", "欢迎使用-game 指令访问七海千春游戏大厅~"),
    "play": HelpGroup("对局相关指令。", hide_in_parent=True),
    "play.xiangqi": game("象棋。", PLACEHOLDER), # TODO
    "play.bw": game("黑白棋。", PLACEHOLDER), # TODO
    "play.cacason": game("卡卡颂。"),
    "cacason": HelpGroup("卡卡颂的规则与扩展。", parents=("play.cacason",), hide_in_parent=True),
    "play.splendor2": game("璀璨宝石：对决。"),
    "play.yahtzee": game("快艇骰子。", "快艇骰子是一个有趣的骰子游戏。游戏限1~4名玩家，玩家每轮扔5个骰子，并且可以重新扔任意数目的骰子至多三次，以凑出特定形状的组合赢得分数。计分板上共有12项：一到六为记扔出的骰子中所有该点数的总和；全选为全部骰子之和；四骰同花为扔出的五个骰子有四个相同，则记全部骰子之和的分数；葫芦为三个骰子点数相同，另外两个点数也相同的形状，记全部骰子之和的分数；小顺为有四个骰子成顺，记15分；大顺为五个骰子成顺，记30分；快艇为五个骰子全部相等，记50分。不满足形状的组合也可以在该项记0分。游戏共有12回合，每回合玩家扔完骰子后，必须从计分板里选择一项计分。特别的是，一到六这六项的分数总和若大于等于63分，则会额外奖励35分。12回合后计算总分，总分高者胜出。"),
    "play.snakebird": game("解谜游戏蛇鸟。", "snakebird是一款类贪吃蛇的单机解谜游戏，不同的是它引入了重力，每行走一步蛇都会受到重力的限制而下落。游戏目标是吃完所有食物后所有蛇都到达开启的出口处。游戏本身也有刺、方块、传送门等多个机制，解谜性满载哦~游戏本身目前在【安卓】上和steam上都有，欢迎使用-play.snakebird.begin 关卡号(目前包含关卡：0~45, *1~*6, final) 游玩这里的副本关卡，使用-play.snakebird.check查看自己已通过的关卡~\n游戏操作：直接输入上下左右移动以及红蓝绿切换蛇即可，输入撤可撤销一步\n欢迎向维护者提交自定义关卡【bushi"),
    "play.maj": game("麻将。", """麻将，可以选国标、日麻、中庸、随机日麻等规则，每个规则还有自己的选项，用-play.maj.rule查看。
QQ 上在私聊里玩：-play.maj.begin 创建房间，其他人-play.maj.join 房间号，人不够用-play.maj.addai补电脑（日麻可以写-play.maj.addai 3 简单，按牌理打），全员-play.maj.confirm后开始。私聊说的话会转发给同桌的人，和出牌不冲突。
Discord 上在频道里玩：/play maj begin 之后都用按钮，点「看手牌」得到只有自己能看见的手牌和出牌按钮。自己的手牌图有红色边框时轮到你打牌，蓝色边框时问你要不要鸣牌或和牌。
对局中发送 看 重新发图，发送 文字 看文字版；QQ 上发送 帮助 查看怎么用文字出牌。每次打牌后停不到 1 秒，有人能鸣牌或和牌时一直等到他选择为止。"""),
    "room": HelpGroup("QQ聊天室，机器人把私聊的话转发给房间里的其他人。", "在 QQ 私聊里使用。进入聊天室后，私聊机器人说的话会转发给房间里的所有人。麻将房间自带聊天室，不需要另外创建。"),
    "achievement": HelpGroup("成就系统。"),
    "tools": HelpGroup("数理小工具。"),
    "tools.asc": HelpGroup("asc/Unicode字符翻译。"),
    "tools.maj": HelpGroup("麻将小助手。"),
    "code": HelpGroup("脚本语言解释器。", "脚本语言解释器。\n使用如-mbf.run 指令运行脚本。"),
    "mbf": HelpGroup("modified brainf**k", """脚本语言modified brainf**k：
有一个由整数组成的堆栈。从左到右依次读取instruction。堆栈为空时欲取出任何数均为0。
.\t向堆栈中塞入一个0
0-9\t堆栈顶数乘以10加输入数。即比如输入一个十进制数135可以使用.135
+-*/%\t弹出堆栈顶两个数并塞入计算后的数。除法取整数除
&|^\t按位运算
><=\t比较栈顶两个数，true视为1，false视为0
_\t栈顶数取负，即比如输入一个数-120可以使用.120_
!\t0变为1，非0变为0
(\t栈顶数+1
)\t栈顶数-1
:\t输入stdin的char至栈顶
;\t输出栈顶的char至stdout，并消耗，超出范围则弹出后不做任何事
[\t如果堆栈顶数为0则跳转至配对的]，并消耗掉栈顶数
{\t与[相反，堆栈顶数非0则跳转至配对的}，并消耗掉栈顶数
]\t如果堆栈顶数非0则跳转回匹配的[，并消耗掉栈顶数
}\t与]相反，堆栈顶数为0则跳转回配对的{，并消耗掉栈顶数
\\\t交换栈顶两数
,\t弹出栈顶数n，并复制栈顶下数第n个数塞回栈顶，n超出范围则弹出n后不做任何事
$\t塞入当前栈包含的整数总数
~\tpop掉栈顶数
\"\t弹出栈顶数n，删除栈顶下数第n个数，n超出范围则弹出n后不做任何事
@\t弹出栈顶数n1之后n2，将输入序列的第n1个字符修改成n2对应的char，n1或n2超出范围则弹出两数后不做任何事
?\t弹出栈顶数n，生成一个0至n-1的随机整数塞回堆栈，n非正则弹出n后不做任何事
#\t复制栈顶数
`\t弹出栈顶数，执行栈顶数对应的char对应的指令。超出范围则弹出后不做任何事
'\t弹出栈顶数n，将输入序列第n个字符对应的ascii塞入堆栈
字母为子程序，子程序与主程序共用堆栈。""", parents=("code",), hide_in_parent=True),
    "live_monitor": HelpGroup("直播监控。", PLACEHOLDER), # TODO
    "misc": HelpGroup("隐藏指令。"),
    "me": HelpGroup("关于我®", "こんにちは～七海千春です～\n维护者：小大圣\n献给：yuyu♥\n友情协助：Randolph（snakebird关卡信息），xxuurruuii&草稿（卡卡颂卡牌绘制），小石\n鸣谢：Python®  c\u0336o\u0336o\u0336l\u0336q\u0336  m\u0336i\u0336r\u0336a\u0336i\u0336 go-cqhttp® cqhttp®  nonebot®  阿里云®\nContact me：shedarshian@gmail.com", order=998),
}
HELP_DES = "查看该命令帮助。\n例：-help tools：查看tools指令的帮助。\n欢迎加入测试群947279366避免刷屏"

# -game 后面的参数到回复的文本，没有参数时用 "" 这一项
# TODO chiharu1 的大厅文本在没有进仓库的 config_data.py（game_center_help）里
game_center: dict[str, str] = {
    "": f"\U0001F6AA七海千春游戏大厅\U0001F6AA\n{PLACEHOLDER}\n使用-help game查看游戏列表。",
}
