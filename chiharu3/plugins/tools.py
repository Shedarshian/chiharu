import asyncio, getopt, hashlib, math, random, re, shlex
from concurrent.futures import CancelledError, TimeoutError
from io import BytesIO
import matplotlib, numpy
from matplotlib import pyplot
from pebble import ThreadPool
from nonebot.adapters import Message
from nonebot.adapters.discord.commands import CommandOption, on_slash_command
from nonebot.adapters.discord.api import SubCommandGroupOption, SubCommandOption, IntegerOption, StringOption, BooleanOption, OptionChoice
from nonebot.params import CommandArg, Depends
from .games.maj import maj
from .helper.calculate import calculate
from .helper.function.function import parser, ParserError
from .helper.helper import User, getUser
from .helper.platform import image, qq_command
pyplot.ioff()
matplotlib.use('Agg')

matcher = on_slash_command(name="tools",
    description="小工具",
    options=[
        SubCommandOption(
            name="cal",
            description="计算器",
            options=[StringOption(
                name="formula",
                description="算式",
                required=True,
            )]),
        SubCommandOption(
            name="function",
            description="函数绘制",
            options=[StringOption(
                name="formula",
                description="算式",
                required=True,
            ),
            StringOption(
                name="begin",
                description="起始范围，默认为0",
            ),
            StringOption(
                name="end",
                description="结束范围，默认为10",
            ),
            StringOption(
                name="step",
                description="步长，默认为0.01",
            )],),
        SubCommandGroupOption(
            name="asc",
            description="Unicode字符翻译",
            options=[
                SubCommandOption(
                    name="check",
                    description="转换字符串到Unicode码",
                    options=[
                        StringOption(
                            name="string",
                            description="字符串",
                            required=True,),
                        BooleanOption(
                            name="hex",
                            description="是否使用十六进制",),
                    ]),
                SubCommandOption(
                    name="trans",
                    description="转换多个数字到Unicode字符",
                    options=[
                        StringOption(
                            name="number_list",
                            description="用空格分隔的数字",
                            required=True,)])
            ]
        ),
        SubCommandGroupOption(
            name="maj",
            description="麻将",
            options=[
                SubCommandOption(
                    name="ten",
                    description="日麻算点器",
                    options=[
                        IntegerOption(
                            name="han",
                            description="和牌的番数",
                            required=True
                        ),
                        IntegerOption(
                            name="pu",
                            description="和牌的符数",
                            min_value=20,
                            required=True
                        ),
                        BooleanOption(
                            name="qin",
                            description="是否为亲家",
                            required=True
                        ),
                        BooleanOption(
                            name="zi",
                            description="是否为子家",
                            required=True
                        )
                    ]
                ),
                SubCommandOption(
                    name="train",
                    description="麻将训练",
                    options=[
                        IntegerOption(
                            name="choice",
                            description="使用数字指定练习题",
                            required=True,
                            choices=[
                                OptionChoice(name="tingpai",value=int(0)),
                                OptionChoice(name="jiaqiangtingpai",value=int(2))
                            ],
                        ),
                        BooleanOption(
                            name="past_answer",
                            description="是否查看上题答案",
                            required=True,
                        )
                    ]
                ),
            ]
        ),
        SubCommandOption(
            name="money",
            description="面基算钱小助手",
            options=[StringOption(
                name="commands",
                description="用分号分隔，如 add 甲;add 乙;bill 甲 30;output oneman 甲，详见 /help tools money",
                required=True,
            )]
        ),
        SubCommandOption(
            name="token",
            description="把大括号里的LaTeX记号转换成Unicode字符",
            options=[StringOption(
                name="string",
                description="如 f(0)={\\aleph}_0",
                required=True,
            )]
        ),
        SubCommandOption(
            name="r",
            description="随机骰子",
            options=[StringOption(
                name="formula",
                description="骰子表达式",
                required=True,
            )]
        ),
    ])

# 以下是两个平台共用的计算部分，平台各自的指令在文件末尾

async def evaluate(formula: str) -> float | str:
    "在子进程中计算，返回字符串表示出错"
    try:
        result = await asyncio.wrap_future(calculate(formula)) # type: ignore
    except (TimeoutError, CancelledError):
        return "time out!"
    if isinstance(result, (float, str)):
        return result
    return 'TypeError ' + str(result)

async def calculator(formula: str) -> str:
    """计算器。计算给定式子的结果。别名：-cal
    运算过程中有浮点布尔列表三种类型，计算结果必须为浮点数。
    可以使用的运算符：
        列表 {1,2,3,4}
        C++中的一元与二元运算符 + - * / ^ == != < <= > >= && || ! 下标[] 下标slice[i:j]
        括号 ( )
        C++中的三目运算符 ? :
        定义临时变量的运算符 := （使用例：(t:=2^3+1)*(t^2-2)
        优先级最低的分隔符 $
        求和 sum[变量名](下限，上限，表达式)或者sum[变量名](列表，表达式) （使用例：sum[t](1,100,sum[n](1,t,2^n/Gamma(n+1)))+sum[t](L:={2,3,5,7},t)/sum[t](L,1))
    可以使用的函数名：
        指数函数exp 自然对数ln 常用对数lg 绝对值abs 开根号sqrt 向下取整floor
        六种三角函数（sin等） 六种反三角函数（asin等） 六种双曲三角函数（sinh等） 六种反双曲三角函数（asinh等）
        误差函数erf 伽马函数Gamma 贝塔函数Beta 双伽马函数psi 不完全伽马函数Gammainc
        黎曼zeta函数或赫尔维茨zeta函数zeta（重载）
        雅克比椭圆函数ellipse_sn ellipse_cn ellipse_dn
        贝塞尔函数BesselJ BesselY BesselK BesselI
        球贝塞尔函数Besselj Bessely Besselk Besseli
        艾里函数Airy Biry
        均匀分布随机数random 高斯分布随机数gauss
    可以使用的常量：
        圆周率pi 自然对数的底e 欧拉常数gamma"""
    if formula == "help":
        return calculator.__doc__ or ""
    return str(await evaluate(formula))

async def plot_function(formula: str, begin: str = "0", end: str = "10", step: str = "0.01") -> bytes | str:
    """绘制函数。语法见-tools.calculator的帮助。
    可用选项：
        -b, --begin: 起始范围，默认为0。
        -e, --end: 结束范围，默认为10。
        -s, --step: 步长，默认为0.01。
        以上三个选项均可以输入表达式，但是在包含空格时需要用引号包裹。
    函数自变量符号为x。
    函数不可包含换行符。在函数包含空格时，请用引号包裹函数体部分。
    也可以在第一行输入选项，换行后输入函数体。"""
    values: list[float] = []
    for text, default in ((begin, ("0", 0.0)), (end, ("10", 10.0)), (step, ("0.01", 0.01))):
        value = default[1] if text == default[0] else await evaluate(text)
        if isinstance(value, str):
            return value
        values.append(value)
    begin_val, end_val, step_val = values
    if step_val <= 0 or end_val <= begin_val:
        return '步长需大于0，结束范围需大于起始范围。'
    num = math.ceil((end_val - begin_val) / step_val)
    if num > 10000:
        return '点数不能大于10000。'
    parser.reset()
    parser.setstate('x')
    try:
        result = parser.parse(formula)
        if isinstance(result, float):
            result2 = result
            result = lambda *args: result2
        result(begin_val)
        x = numpy.linspace(begin_val, end_val, num + 1)
        loop = asyncio.get_event_loop()
        with ThreadPool() as pool:
            future = pool.map(result, x, timeout=30)
            y = await loop.run_in_executor(None, lambda: list(future.result()))
    except (TimeoutError, CancelledError):
        return "time out!"
    except IndexError:
        return '请输入一元函数。'
    except ParserError as e:
        return 'SyntaxError: ' + str(e)
    except Exception as e:
        return type(e).__name__ + ': ' + str(e)
    pyplot.clf()
    pyplot.plot(x, y)
    buffer = BytesIO()
    pyplot.savefig(buffer)
    return buffer.getvalue()

def asc_check(string: str, hex: bool) -> str:
    format_string = "U+{:x}" if hex else "{}"
    return '对应数字是：\n' + ' '.join([format_string.format(ord(x)) for x in string])

def asc_trans(number_list: str) -> str:
    def _(x):
        if x.startswith('U+'):
            return int(x[2:], 16)
        return int(x)
    try:
        return '对应字符是：\n' + ''.join([chr(_(i)) for i in number_list.split()])
    except (ValueError, OverflowError):
        return '请输入十进制数字或U+xxx十六进制数字。'

def maj_ten(han: int, pu: int, qin: bool, zi: bool) -> str:
    def ceil(x, base = 100):
        return base * math.ceil(x / base)
    if pu % 10 != 0 and pu != 25:
        pu = ceil(pu, 10)
    if han <= 5:
        ten_base = pu * 2 ** (han + 2)
        ten_qin = ceil(6 * ten_base)
        ten_zi = ceil(4 * ten_base)
        if ten_qin >= 12000:
            str_qin = '満贯，12000点，4000ALL'
        else:
            str_qin = '%i点，%iALL' % (ten_qin, ceil(ten_qin / 3))
        if ten_zi >= 8000:
            str_zi = '満贯，8000点，2000，4000'
        else:
            str_zi = '%i点，%i，%i' % (ten_zi, ceil(ten_base), ceil(2 * ten_base))
    else:
        if han >= 13:
            i = 3
        else:
            i = {6: 0, 7: 0, 8: 1, 9: 1, 10: 1, 11: 2, 12: 2}[han]
        str_i = ['跳満', '倍満', '三倍満', '役満'][i]
        int_i = [3000, 4000, 6000, 8000][i]
        str_qin = '%s，%i点，%iALL' % (str_i, int_i * 6, int_i * 2)
        str_zi = '%s，%i点，%i，%i' % (str_i, int_i * 4, int_i, int_i * 2)
    if qin == zi:
        return '親家：%s\n子家：%s' % (str_qin, str_zi)
    return str_qin if qin else str_zi

daan: dict[User, str] = {}

def maj_train(user: User, choice: str, past_answer: bool) -> str:
    if past_answer:
        if user not in daan:
            return '没有当前题目'
        return '答案为：' + str(daan.pop(user))
    if choice == '0':
        str_title = '清一色听牌训练（排序，无暗杠，无鸣牌，不含七对）\n'
        _continue = True
        stack = []
        while _continue:
            stack = []
            for i in range(4):
                if random.random() < 0.3:
                    a = random.randint(1, 9)
                    stack.append(a)
                    stack.append(a)
                    stack.append(a)
                else:
                    a = random.randint(1, 7)
                    stack.append(a)
                    stack.append(a + 1)
                    stack.append(a + 2)
            a = random.randint(1, 9)
            stack.append(a)
            stack.append(a)
            stack.sort()
            stack.pop(random.randint(0, len(stack) - 1))
            test = [0, 0, 0, 0, 0, 0, 0, 0, 0]
            for i in stack:
                test[i - 1] += 1
            _continue = False
            for i in test:
                if i > 4:
                    _continue = True
        strout = str_title + ''.join(map(str, stack))
        result = maj.MajHai.getTenOneColor(map(lambda x: x - 1, stack))
        daan[user] = \
            ''.join(map(lambda x: str(x[0] + 1), filter(lambda x: x[1] > 0, enumerate(map(len, result)))))
        return strout
    if choice == '2':
        str_title = '清一色加强型听牌训练（排序，无暗杠，无鸣牌，不含七对）\n'
        stack = []
        for i in range(random.randint(5, 8)):
            if random.random() < 0.3:
                a = random.randint(1, 9)
                stack.append(a)
                stack.append(a)
                stack.append(a)
            else:
                a = random.randint(1, 7)
                stack.append(a)
                stack.append(a + 1)
                stack.append(a + 2)
        a = random.randint(1, 9)
        stack.append(a)
        stack.append(a)
        stack.sort()
        stack.pop(random.randint(0, len(stack) - 1))
        strout = str_title + ''.join(map(str, stack))
        result = maj.MajHai.getTenOneColor(map(lambda x: x - 1, stack))
        daan[user] = \
            ''.join(map(lambda x: str(x[0] + 1), filter(lambda x: x[1] > 0, enumerate(map(len, result)))))
        return strout
    return train_doc
train_doc = """麻将训练。
使用数字指定练习题，-a为查看上题答案。
0：清一色听牌训练（排序，无暗杠，无鸣牌，不含七对）
2：清一色加强型听牌训练（排序，无暗杠，无鸣牌，不含七对）"""

def roll(formula: str) -> str:
    from .helper.dice.dice import parser, ParserError
    try:
        return '骰子结果为：\n' + '\n='.join(parser.parse(formula).compute())
    except ParserError as e:
        return 'SyntaxError: ' + str(e)
    except Exception as e:
        return type(e).__name__ + ': ' + str(e)

# Discord

@matcher.handle_sub_command("cal")
async def cal1(formula: CommandOption[str]):
    await matcher.send_response(f"您想要计算的式子是：{formula}\n少女计算中...")
    await matcher.edit_response(f"您想要计算的式子是：{formula}\n{await calculator(formula)}")

@matcher.handle_sub_command("function")
async def function1(formula: CommandOption[str], begin: CommandOption[str | None],
                    end: CommandOption[str | None], step: CommandOption[str | None]):
    await matcher.send_deferred_response()
    result = await plot_function(formula, begin or "0", end or "10", step or "0.01")
    await matcher.edit_response(image(result, func_name(formula, begin, end, step)) if isinstance(result, bytes) else result)
def func_name(*args) -> str:
    return f"func_{hashlib.sha256(' '.join(map(str, args)).encode()).hexdigest()[:32]}.png"

@matcher.handle_sub_command('asc', 'check')
async def asc_check1(string: CommandOption[str], hex: CommandOption[bool | None]):
    await matcher.send_response(asc_check(string, bool(hex)))

@matcher.handle_sub_command('asc', 'trans')
async def asc_trans1(number_list: CommandOption[str]):
    await matcher.send_response(asc_trans(number_list))

@matcher.handle_sub_command('maj', 'ten')
async def maj_ten1(han: CommandOption[int], pu: CommandOption[int], qin: CommandOption[bool], zi: CommandOption[bool]):
    await matcher.send_response(maj_ten(han, pu, qin, zi))

@matcher.handle_sub_command('maj', 'train')
async def maj_train1(choice: CommandOption[int], past_answer: CommandOption[bool], user: User = Depends(getUser)):
    await matcher.send_response(maj_train(user, str(choice), past_answer))

@matcher.handle_sub_command('r')
async def roll1(formula: CommandOption[str]):
    await matcher.send_response(roll(formula))

# QQ，参数格式与 chiharu1 相同，原来 misc 下的指令改到 tools 下

async def get_text(message: Message = CommandArg()) -> str:
    return message.extract_plain_text().strip()
def getopts(text: str, short: str, long: list[str] = []) -> tuple[dict[str, str], list[str]] | str:
    try:
        opts, args = getopt.gnu_getopt(shlex.split(text), short, long)
    except getopt.GetoptError as e:
        return '参数错误！' + str(e)
    except ValueError: # 引号不成对
        return '参数错误！引号不成对'
    return dict(opts), args

qq_cal = qq_command("tools.calculator", "cal", "tools.cal", args="算式", des="计算器。别名：-cal", doc=calculator.__doc__ or "")
@qq_cal.handle()
async def qq_calculator(formula: str = Depends(get_text)):
    await qq_cal.send(await calculator(formula or "help"))

qq_function = qq_command("tools.function", args="[-b begin=0] [-e end=10] [-s step=0.01] 函数", des="绘制函数",
    doc=plot_function.__doc__ or "")
@qq_function.handle()
async def qq_plot_function(text: str = Depends(get_text)):
    first, *els = text.split('\n')
    if len(els) >= 2:
        await qq_function.finish('函数不可包含换行符。')
    if isinstance(ret := getopts(first, 'b:e:s:', ['begin=', 'end=', 'step=']), str):
        await qq_function.finish(ret)
    opts, args = ret
    if not (formula := els[0].strip() if els else ''.join(args)):
        await qq_function.finish('请输入函数。')
    result = await plot_function(formula,
        opts.get('-b', opts.get('--begin', "0")), opts.get('-e', opts.get('--end', "10")), opts.get('-s', opts.get('--step', "0.01")))
    await qq_function.send(image(result) if isinstance(result, bytes) else result)

qq_asc_check = qq_command("tools.asc.check", args="[-h] 字符串", des="转换字符串到Unicode码",
    doc="可用选项：\n    -h/--hex，转换至U+xxxxx十六进制输出")
@qq_asc_check.handle()
async def qq_AscCheck(text: str = Depends(get_text)):
    match = re.match(r'(-h|--hex)\s+', text)
    await qq_asc_check.send(asc_check(text[match.end():] if match else text, match is not None))

qq_asc_trans = qq_command("tools.asc.trans", args="数字...", des="转换多个数字到Unicode字符",
    doc="例：-tools.asc.trans 21315 U+6625")
@qq_asc_trans.handle()
async def qq_AscTrans(text: str = Depends(get_text)):
    await qq_asc_trans.send(asc_trans(text))

qq_ten = qq_command("tools.maj.ten", args="几番几符 [亲家] [子家]", des="日麻算点器",
    doc="输入几番几符，可计算得点。可额外指定亲家或子家。\n例：-tools.maj.ten 3番40符 亲家")
@qq_ten.handle()
async def qq_maj_ten(text: str = Depends(get_text)):
    pu_match = re.search(r'(\d+)符', text)
    han_match = re.search(r'(\d+)番', text)
    if not pu_match or not han_match:
        await qq_ten.finish('输入格式有误。请输入几番几符。')
    await qq_ten.send(maj_ten(int(han_match.group(1)), int(pu_match.group(1)),
        re.search('亲家|親家', text) is not None, '子家' in text))

qq_train = qq_command("tools.maj.train", args="0 | 2 | -a", des="麻将训练", doc=train_doc)
@qq_train.handle()
async def qq_maj_train(text: str = Depends(get_text), user: User = Depends(getUser)):
    args = text.split()
    await qq_train.send(maj_train(user, args[0] if args else "", '-a' in args))

qq_roll = qq_command("tools.r", args="骰子表达式", des="随机骰子",
    doc="使用例：-tools.r 3d20+d6+2d\nd前不填默认为1，d后不填默认为100")
@qq_roll.handle()
async def qq_roll_handle(text: str = Depends(get_text)):
    await qq_roll.send(roll(text))
