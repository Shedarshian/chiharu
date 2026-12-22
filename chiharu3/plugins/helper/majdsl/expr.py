"""DSL 里的表达式：Python 表达式的一个子集，先查白名单再编译。"""
import ast, re

OK = (ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.BinOp, ast.Add, ast.Sub, ast.Mult, ast.Div,
      ast.FloorDiv, ast.Mod, ast.Pow, ast.BitAnd, ast.BitOr, ast.BitXor, ast.UnaryOp, ast.Not, ast.USub,
      ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE, ast.In, ast.NotIn, ast.Is, ast.IsNot,
      ast.Call, ast.keyword, ast.IfExp, ast.GeneratorExp, ast.ListComp, ast.SetComp, ast.DictComp,
      ast.comprehension, ast.Name, ast.Load, ast.Store, ast.Constant, ast.Tuple, ast.List, ast.Set, ast.Dict,
      ast.Attribute, ast.Subscript, ast.Slice, ast.Starred)

class ExprError(Exception):
    pass

# 中文写法 -> 内部名字。规则里两种都能写，也能混写。
ZH_WORD = {'且': 'and', '或': 'or', '非': 'not', '属于': 'in', '若': 'if', '否则': 'else', '对': 'for', '真': 'True', '假': 'False', '空': 'None'}
ZH_NAME = {
    # 番种里
    '全部牌': 'tiles', '面子组': 'blocks', '取': 'of', '手牌': 'hand', '其余手牌': 'rest', '和牌张': 'win', '和牌面子': 'winblock',
    '是自摸': 'tsumo', '是门清': 'closed', '门清': 'closed', '副露组': 'melds', '牌型': 'shape', '花色组': 'suits', '百搭数': 'wilds', '状态': 'flags',
    '牌山剩余': 'wall', '风位': 'wind', '指示牌': 'indicators', '见到': 'seen', '里指示牌': 'ura', '各标记': 'marks', '已计番种': 'got', '各值': 'values',
    '数牌花色': 'numsuits', '所有数字': 'ranks', '最小数': 'lo', '最大数': 'hi', '所有牌种': 'kinds', '百搭牌种': 'wildkinds',
    # 流程里
    '座位': 'seat', '庄家': 'dealer', '其他人': 'others', '在场的人': 'active', '各家': 'players', '自己': 'me', '供托': 'pot', '本场': 'honba',
    '赢家': 'winner', '铳家': 'loser', '付方': 'payer', '收方': 'payee', '总分': 'total', '这张': 'tile', '谁打的': 'src', '听的牌': 'waits',
    '打后听牌': 'waits_after', '某家听牌': 'waits_of', '能和': 'win_ok', '自己牌河': 'river', '窗口': 'window', '各家分数': 'scores',
    '打者状态': 'src_flags', '第一巡': 'first', '选择': 'choice', '被鸣走': 'called', '被和走': 'won', '各赢家': 'winners', '结局': 'ending',
    # 函数
    '数量': 'len', '合计': 'sum', '任一': 'any', '全都': 'all', '最大': 'max', '最小': 'min', '排序': 'sorted', '去重': 'set', '范围': 'range',
    '进位': 'ceil', '最高几项': 'top', '抽一张': 'pick', '掷骰': 'dice', '几率': 'chance', '加数字': 'plus', '后一张': 'succ',
    # 效果
    '摸牌': 'draw', '打牌': 'discard', '组副露': 'meld', '升级副露': 'upgrade', '和牌': 'do_win', '回合': 'turn', '立状态': 'flag', '去状态': 'unflag',
    '离场': 'leave', '结束': 'end', '交供托': 'deposit', '翻指示牌': 'reveal', '设变量': 'assign', '结算': 'settle', '退还': 'refund', '公开': 'show', '收回公开': 'hide', '公开的牌': 'shown', '补花': 'replace', '亮牌': 'side', '听张': 'ready', '原副露': 'old'}
ZH_ATTR = {'种类': 'kind', '牌': 'tiles', '是明': 'open', '是副露': 'fulu', '含和牌张': 'win', '百搭数': 'wilds', '花色': 'suit', '数字': 'rank',
           '张数': 'size', '方式': 'via', '来自': 'src', '名字': 'name', '分数': 'score', '变量': 'vars', '状态': 'flags', '座位': 'seat', '公开的牌': 'shown',
           '经过': 'path', '出牌记录': 'casts', '是摸切': 'drawn', '是宣言': 'declare', '被谁拿走': 'taken', '行动名': 'action'}
ZH_KW = {'明': 'open', '直到': 'until', '步长': 'step', '给谁': 'to'}
ZH_ALL = {**ZH_NAME, **ZH_WORD}

def halfwidth(s):
    """全角标点换成半角，方便用中文输入法写规则。"""
    return s.translate(str.maketrans('：；，（）＝＋－＊／＜＞【】｛｝｜！　＃＠“”‘’', ':;,()=+-*/<>[]{}|! #@""\'\''))

class _Tidy(ast.NodeTransformer):
    def visit_Name(self, n):
        n.id = ZH_NAME.get(n.id, n.id); return n
    def visit_Attribute(self, n):
        self.generic_visit(n); n.attr = ZH_ATTR.get(n.attr, n.attr); return n
    def visit_keyword(self, n):
        self.generic_visit(n); n.arg = ZH_KW.get(n.arg, n.arg); return n
    def visit_BinOp(self, n):
        self.generic_visit(n)
        if isinstance(n.op, ast.Pow):
            return ast.copy_location(ast.Call(ast.Name('power', ast.Load()), [n.left, n.right], []), n)
        return n

def power(a, b):
    if abs(b) > 64 or abs(a) > 10 ** 6: raise ValueError('乘方太大')
    return a ** b

class Vec(dict):
    """带单位的数值，例如 1番 + 30符。"""
    def __add__(self, o):
        if o == 0: return self
        return Vec({k: self.get(k, 0) + o.get(k, 0) for k in {**self, **o}})
    __radd__ = __add__
    def __mul__(self, n):
        return Vec({k: v * n for k, v in self.items()})
    __rmul__ = __mul__
    def __hash__(self):
        return hash(tuple(sorted(self.items())))

class Expr:
    __slots__ = ('src', 'code', 'names', 'where', 'tree')
    def __init__(self, src, units=(), where=''):
        self.src, self.where = src.strip(), where
        text = re.sub(r"'[^']*'|\"[^\"]*\"|(?<![\w.])[^\W\d]\w*", lambda m: ZH_WORD.get(m[0], m[0]), self.src)
        for u in units:
            text = re.sub(rf'(?<![\w.])(\d+){u}(?!\w)', rf"unit(\1, '{u}')", text)
        try:
            tree = ast.parse(text, mode='eval')
        except SyntaxError as e:
            raise ExprError(f'{where}：表达式写错了：{self.src}（{e.msg}）') from None
        tree = ast.fix_missing_locations(_Tidy().visit(tree))
        self.tree = tree.body
        bound = set()
        for n in ast.walk(tree):
            if not isinstance(n, OK):
                raise ExprError(f'{where}：不允许使用 {type(n).__name__}：{self.src}')
            if isinstance(n, ast.Attribute) and n.attr.startswith('_'):
                raise ExprError(f'{where}：不允许访问 {n.attr}')
            if isinstance(n, ast.Name):
                if n.id.startswith('_'):
                    raise ExprError(f'{where}：不允许使用 {n.id}')
                if isinstance(n.ctx, ast.Store):
                    bound.add(n.id)
        self.names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} - bound
        self.code = compile(tree, where or '<dsl>', 'eval')
    def __call__(self, env):
        try:
            return eval(self.code, env)
        except ExprError:
            raise
        except Exception as e:
            raise ExprError(f'{self.where}：计算出错：{self.src}（{type(e).__name__}: {e}）') from e

BUILTINS = dict(len=len, sum=sum, any=any, all=all, max=max, min=min, sorted=sorted, set=set, range=range, abs=abs,
                zip=zip, enumerate=enumerate, list=list, tuple=tuple, int=int, bool=bool, unit=lambda n, u: Vec({u: n}),
                power=power, ceil=lambda x, b=1: -(-x // b) * b)
BASE_NAMES = set(BUILTINS) | {'True', 'False', 'None'}

class Env(dict):
    """名字按需求值：先找现成变量，再找规则里的 let / def，结果缓存。"""
    def __init__(self, rule, lazy=None, **kw):
        super().__init__(BUILTINS)
        self['__builtins__'] = {}
        self.rule = rule
        self.update(rule.consts)
        self.update(kw)
        self.lazy = dict(lazy or {})
    def __missing__(self, name):
        if name in self.lazy:
            v = self.lazy[name]()
        elif name in self.rule.lets:
            v = self.rule.lets[name](self)
        elif name in self.rule.defs:
            params, body = self.rule.defs[name]
            def v(*args, **kwargs):
                if len(args) + len(kwargs) != len(params):
                    raise ExprError(f'{name} 需要 {len(params)} 个参数')
                e = Env(self.rule); e.parent = self
                e.lazy = {k: (lambda k=k: self[k]) for k in body.names if k not in params and k not in e}
                e.update(zip(params, args)); e.update(kwargs)
                return body(e)
        else:
            raise ExprError(f'没有定义的名字：{name}')
        self[name] = v
        return v
