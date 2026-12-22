"""面基算钱小助手 tools.money 和 Unicode 字符翻译 tools.token。/tools 的选项表在 tools.py 里。"""
import re
from functools import cache
from os import path
from nonebot.adapters.discord.commands import CommandOption
from nonebot.params import Depends
from .helper.helper import rel
from .helper.platform import qq_command, respond
from .tools import get_text, matcher

class MoneyError(Exception):
    pass
class MoneyComputer:
    def __init__(self):
        self.money: dict[str, float] = {}
    def find(self, name: str) -> str:
        if name not in self.money:
            raise MoneyError(f"未发现此人：{name}，请先使用add {name}增加。")
        return name
    def output(self, name: str) -> str:
        "所有金额交换全部支付给此人/由此人支付"
        def _f():
            for m, money in self.money.items():
                if m != name:
                    if money < 0:
                        yield "%s should give %s %f yuan" % (m, name, abs(money))
                    elif money > 0:
                        yield "%s should give %s %f yuan" % (name, m, money)
        return "\n".join(_f())
    def process(self, command: str) -> str | None:
        match command.split():
            case []:
                pass
            case ["clear"]:
                self.money = {}
            case ["add", name]:
                self.money.setdefault(name, 0.)
            case ["bill", payer, amount, *names]:
                if not re.fullmatch(r"-?\d+(\.\d*)?|-?\.\d+", amount):
                    raise MoneyError(f"金额有误：{amount}")
                self.find(payer)
                debtors = [self.find(name) for name in names] or list(self.money)
                self.money[payer] += float(amount)
                for name in debtors:
                    self.money[name] -= float(amount) / len(debtors)
            case ["output", "oneman", name]:
                return self.output(self.find(name))
            case _:
                raise MoneyError(f"未能识别：{command.strip()}")
        return None

def compute_money(text: str) -> str:
    """面基算钱小助手。

每行为一条指令，也可以用分号分隔。指令：
clear: 清除所有数据。
add [人名]: 增加一个人。
bill [人名] [金额] [可选：需付费的人名列表]: 增加一个需付费账单，人名列表为空则默认【包括自己的】所有人。
output [策略] [参数]: 输出金额交换。策略目前有：
    oneman [参数：人名]: 所有金额交换全部支付给此人/由此人支付。"""
    computer = MoneyComputer()
    try:
        results = [computer.process(line) for line in re.split(r"[\n;；]", text)]
    except MoneyError as e:
        return str(e)
    outputs = [r for r in results if r is not None]
    if not outputs:
        return "没有输出，请在最后加上output oneman [人名]。"
    return "结果为：" + "\n".join(outputs)

@cache
def token_table() -> dict[str, str]:
    """LaTeX 记号到字符。数据目录里有 chiharu1 的 unicode.txt 时，其中的内容优先。"""
    files = [(path.join(path.dirname(path.abspath(__file__)), "assets", "unicoder.vim"), "utf-8"),
             (rel("unicode.txt"), "utf-16")]
    table: dict[str, str] = {}
    for file, encoding in files:
        if not path.exists(file):
            continue
        with open(file, encoding=encoding) as f:
            for line in f:
                if match := re.search(r"'(.*)'\s*:\s*'(.*)'", line):
                    table[match.group(1)] = match.group(2)
                elif match := re.search(r'"(.*)"\s*:\s*"(.*)"', line):
                    key, value = (re.sub(r"\\(.)", r"\1", s) for s in match.groups())
                    table[key] = value
    return table

def translate_token(text: str) -> str:
    """Unicode字符翻译。
将输入文本中大括号包含的token转换成latex中包含的unicode字符。
使用的替换为：https://github.com/joom/latex-unicoder.vim/blob/master/autoload/unicoder.vim, https://pastebin.com/jxHsjQK0
例：-tools.token f(0)={\\aleph}_0,f({\\alpha}+1)={\\aleph}_{\\alpha}"""
    if not text:
        return translate_token.__doc__ or ""
    result, token, depth = "", "", 0
    for c in text:
        if c == "}":
            depth -= 1
            if depth < 0:
                break
            if depth == 0:
                if token not in token_table():
                    return f"字符{token}未能识别"
                result += token_table()[token]
                token = ""
                continue
        if depth > 0:
            token += c
        elif c != "{":
            result += c
        if c == "{":
            depth += 1
    if depth != 0:
        return "大括号不匹配。"
    return "对应字符是：\n" + result

@matcher.handle_sub_command("money")
async def money1(commands: CommandOption[str]):
    await respond(matcher, compute_money(commands))
@matcher.handle_sub_command("token")
async def token1(string: CommandOption[str]):
    await respond(matcher, translate_token(string))

qq_money = qq_command("tools.money", args="指令", des="面基算钱小助手", doc=compute_money.__doc__ or "")
@qq_money.handle()
async def qq_money_handle(text: str = Depends(get_text)):
    await qq_money.send(compute_money(text) if text else compute_money.__doc__ or "")
qq_token = qq_command("tools.token", args="字符串", des="Unicode字符翻译", doc=translate_token.__doc__ or "")
@qq_token.handle()
async def qq_token_handle(text: str = Depends(get_text)):
    await qq_token.send(translate_token(text))
