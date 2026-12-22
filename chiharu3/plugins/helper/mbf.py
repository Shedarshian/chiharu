"""mbf（modified brainf**k）的解释器，在子进程里运行。

Windows 的子进程会重新导入这个模块，所以这里不能依赖已经初始化的 nonebot，子程序表也要作为参数传进来。
"""
import operator, random
from typing import NamedTuple
from pebble import concurrent

MAX_RUNTIME = 10000000

BINARY = {
    "+": operator.add, "-": operator.sub, "*": operator.mul, "/": operator.floordiv, "%": operator.mod,
    "&": operator.and_, "|": operator.or_, "^": operator.xor,
    ">": lambda i, j: int(i > j), "<": lambda i, j: int(i < j), "=": lambda i, j: int(i == j),
}
UNARY = {"_": operator.neg, "!": lambda i: int(i == 0), "(": lambda i: i + 1, ")": lambda i: i - 1}

class Result(NamedTuple):
    output: str
    runtime: int
    message: str # 提前停止的原因，正常结束时为空

class InputUsedOut(Exception):
    pass
class TimeOut(Exception):
    pass

def match_brackets(code: list[str]) -> dict[int, int]:
    "没有配对的左括号跳到结尾，没有配对的右括号跳到开头"
    jumps: dict[int, int] = {}
    for left, right in ("[]", "{}"):
        stack: list[int] = []
        for pos, char in enumerate(code):
            if char == left:
                stack.append(pos)
            elif char == right:
                jumps[pos] = stack.pop() if stack else -1
                if jumps[pos] >= 0:
                    jumps[jumps[pos]] = pos
        for pos in stack:
            jumps[pos] = len(code) - 1
    return jumps

def to_char(i: int) -> str | None:
    return chr(i) if 0 <= i < 0x110000 else None

class Machine:
    def __init__(self, stdin: str, subs: dict[str, str]):
        self.stdin = iter(stdin)
        self.subs = subs
        self.stack: list[int] = [] # 子程序与主程序共用
        self.output: list[str] = []
        self.runtime = 0
    def pop(self) -> int:
        return self.stack.pop() if self.stack else 0
    def run(self, source: str):
        code = list(source)
        jumps = match_brackets(code)
        pos = 0
        while pos < len(code):
            self.runtime += 1
            if self.runtime > MAX_RUNTIME:
                raise TimeOut
            char: str | None = code[pos]
            while char == "`": # 执行栈顶数对应的指令
                char = to_char(self.pop())
            if char in ("[", "]", "{", "}"):
                nonzero = self.pop() != 0
                if nonzero == (char in "]{") and pos in jumps:
                    pos = jumps[pos]
            elif char == "@":
                i, new = self.pop(), to_char(self.pop())
                if 0 <= i < len(code) and new is not None:
                    code[i] = new
                    jumps = match_brackets(code)
            elif char == "'":
                i = self.pop()
                if 0 <= i < len(code):
                    self.stack.append(ord(code[i]))
            elif char is not None:
                self.step(char)
            pos += 1
    def step(self, char: str):
        "与当前位置无关的指令"
        stack = self.stack
        if char == ".":
            stack.append(0)
        elif char in "0123456789":
            stack.append(self.pop() * 10 + int(char))
        elif char in BINARY:
            i, j = self.pop(), self.pop()
            stack.append(BINARY[char](i, j))
        elif char in UNARY:
            stack.append(UNARY[char](self.pop()))
        elif char == ":":
            if (c := next(self.stdin, None)) is None:
                raise InputUsedOut
            stack.append(ord(c))
        elif char == ";":
            if (c := to_char(self.pop())) is not None:
                self.output.append(c)
        elif char == "\\":
            i, j = self.pop(), self.pop()
            stack += [i, j]
        elif char == ",":
            i = self.pop()
            if 1 <= i <= len(stack):
                stack.append(stack[-i])
        elif char == "$":
            stack.append(len(stack))
        elif char == "~":
            self.pop()
        elif char == '"':
            i = self.pop()
            if 1 <= i <= len(stack):
                del stack[-i]
        elif char == "?":
            i = self.pop()
            if i > 0:
                stack.append(random.randrange(i))
        elif char == "#":
            i = self.pop()
            stack += [i, i]
        elif char in self.subs:
            self.run(self.subs[char])

def interpret(code: str, stdin: str, subs: dict[str, str]) -> Result:
    machine = Machine(stdin, subs)
    message = ""
    try:
        machine.run(code)
    except InputUsedOut:
        message = "stdin used out!"
    except TimeOut:
        message = "time out!"
    except ZeroDivisionError:
        message = "ZeroDivisionError: integer division or modulo by zero"
    except RecursionError:
        message = "RecursionError: 子程序嵌套过深"
    except MemoryError:
        message = "MemoryError"
    # 孤立的代理字符不能编码成 UTF-8 发送
    output = ''.join(machine.output).encode("utf-8", "replace").decode("utf-8")
    return Result(output, machine.runtime, message)

@concurrent.process(timeout=15)
def run(code: str, stdin: str, subs: dict[str, str]) -> Result:
    return interpret(code, stdin, subs)
