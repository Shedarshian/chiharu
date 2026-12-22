"""计算器在子进程里运行的部分。

Windows 的子进程会重新导入这个模块，所以这里不能依赖已经初始化的 nonebot。
"""
from pebble import concurrent
from .function.function import parser, ParserError

@concurrent.process(timeout=30)
def calculate(s):
    parser.reset()
    parser.max_sum = 10000
    try:
        ret = parser.parse(s)
        if isinstance(ret, float):
            return ret
        else:
            return ret()
    except ParserError as e:
        return 'SyntaxError: ' + str(e)
    except Exception as e:
        return type(e).__name__ + ': ' + str(e)
