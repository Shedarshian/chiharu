"""新时代24点。解答库是 assets/24p 里每组数字一个文件，由 chiharu1 的 24p.py 生成。

文件每行是“结果 算式<两个制表符>逆波兰式”，文件名是从小到大排好的数字。
"""
import itertools, random, re
from os import path
from nonebot.adapters.discord.api import IntegerOption, StringOption, SubCommandOption
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.params import Depends
from .helper.platform import qq_command, respond
from .tools import get_text

FOLDER = path.join(path.dirname(path.abspath(__file__)), "assets", "24p")

matcher = on_slash_command(name="misc",
    description="隐藏指令",
    options=[
        SubCommandOption(
            name="24p",
            description="新时代24点"),
        SubCommandOption(
            name="24pans",
            description="新时代24点对答案",
            options=[StringOption(
                name="digits",
                description="题目里的数字，如789",
                required=True,
            ),
            IntegerOption(
                name="result",
                description="要得到的结果，如24",
                required=True,
            )]),
    ])

def solutions(digits: str) -> list[tuple[int, str]]:
    with open(path.join(FOLDER, digits + ".txt"), encoding="utf-8") as f:
        return [(int(result), formula) for result, formula in
                (line.split("\t\t")[0].split(" ", 1) for line in f)]

def question(answer_command: str) -> str:
    digits = ''.join(random.choice(list(itertools.combinations_with_replacement('123456789', 3))))
    result = random.choice(list({r for r, _ in solutions(digits) if r < 1000}))
    return f"新时代24点 {' '.join(digits)}->{result}\n允许使用根号阶乘小数点n次根号，例：1 2 5->(.5√2)!+1=25\n" \
        f"查询答案请输入{answer_command.format(digits=digits, result=result)}"

def answer(digits: str, result: int) -> str:
    if not re.fullmatch("[0-9]+", digits):
        return "未找到此数字组合。"
    try:
        formulas = [f for r, f in solutions(''.join(sorted(digits))) if r == result]
    except FileNotFoundError:
        return "未找到此数字组合。"
    if not formulas:
        return "无解或数字过大。"
    return "答案是：" + formulas[0] if len(formulas) == 1 else "答案有：\n" + "\n".join(formulas)

@matcher.handle_sub_command("24p")
async def p24():
    await matcher.send_response(question("/misc 24pans digits:{digits} result:{result}"))
@matcher.handle_sub_command("24pans")
async def p24ans(digits: CommandOption[str], result: CommandOption[int]):
    await respond(matcher, answer(digits, result))

qq_p24 = qq_command("misc.24p", des="新时代24点")
@qq_p24.handle()
async def qq_p24_handle():
    await qq_p24.send(question("-misc.24pans {digits} {result}"))
qq_p24ans = qq_command("misc.24pans", args="数字 结果", des="新时代24点对答案", doc="例：-misc.24pans 789 24：查询如何使用789拼24。")
@qq_p24ans.handle()
async def qq_p24ans_handle(text: str = Depends(get_text)):
    if not (match := re.fullmatch(r"([0-9]+)\s+([0-9]+)", text)):
        await qq_p24ans.finish("请输入例如-misc.24pans 789 24查询如何使用789拼24。")
    await qq_p24ans.send(answer(match.group(1), int(match.group(2))))
