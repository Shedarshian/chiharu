"""读取 .maj 规则文件，得到 Rule（中间表示）。extends / 按名字覆盖 / delete 都在这里处理。"""
import hashlib
import ast, re, pathlib, itertools
from dataclasses import dataclass, field
from functools import cached_property
from .expr import Env, Expr, ExprError, BASE_NAMES, ZH_ALL, halfwidth

class RuleError(Exception):
    pass

OPTIONS_VERSION = 4       # 存档记的是每次选了第几个选项，所以引擎列选项的方式改变时要加一，旧存档就不会被错误地继续
ZH_SEC = {'选项': 'options', '牌': 'tiles', '面子': 'blocks', '和牌型': 'shapes', '定义': 'def', '番种': 'yaku', '算分': 'score', '设置': 'setup',
          '行动': 'actions', '触发': 'on', '支付': 'pay', '整场': 'match', '画图': 'draw'}
ZH_HEAD = {'规则 ': 'rule ', '继承 ': 'extends ', '删除 ': 'delete ', '介绍 ': 'about ', '默认 ': 'default ', '使用 ': 'use '}
ZH_KEY = {'tiles': {'张数': 'count', '标记': 'mark', '百搭': 'wild', '每局': 'let', '改牌': 'change'}, 'score': {'单位': 'units', '独占': 'exclusive', '总分': 'total', '能和': 'valid'},
          'setup': {'人数': 'players', '起手': 'deal', '摸牌数': 'draw', '王牌': 'dead', '指示牌': 'dora', '起始分': 'start', '连庄': 'renchan', '终局': 'finish',
                    '开局前': 'before', '多家和流局': 'ron_abort', '最多几家和': 'ron_limit', '补王牌': 'refill', '接着摸指示牌': 'dead_dora', '公开状态': 'public', '暗杠扣放': 'kan_hidden'}}
ZH_KEY['match'] = ZH_KEY['setup']
ZH_KEY['draw'] = {'牌': 'tile', '标记': 'mark', '角标': 'corner', '滤镜': 'tint', '加牌': 'stack', '每行': 'row', '中央': 'center', '合计': 'sum', '名牌': 'label'}
ZH_FN = {'顺': 'run', '同': 'same', '各一': 'each', '图案': 'tiles', '特判': 'special'}
ZH_OPT = {'副露限定': 'fulu', '门清限定': 'closed', '不重复': 'distinct', '循环': 'run=cycle', '不成顺': 'run=none'}
ZH_WIN = {'自己回合': 'turn', '打牌': 'discard', '加杠': 'upgrade', '暗杠': 'meld', '开局': 'deal', '每家开局': 'deal_each', '公开': 'show', '摸牌': 'draw', '副露': 'meld', '放过': 'pass',
          '打完': 'discarded', '离场': 'leave', '终了': 'end', '和牌': 'win', '下家': 'next', '可多家': 'all'}

class Kind:
    """牌种。rank 可以是任意整数，copies 可以是任意张数。"""
    __slots__ = ('idx', 'suit', 'rank', 'name', 'copies', 'attrs')
    def __init__(self, idx, suit, rank, name, copies):
        self.idx, self.suit, self.rank, self.name, self.copies = idx, suit, rank, name, copies
        self.attrs = frozenset()
    def __repr__(self): return self.name
    def __lt__(self, o): return self.idx < o.idx
    def __hash__(self): return self.idx
    def __eq__(self, o): return self is o or (isinstance(o, Kind) and o.idx == self.idx)

@dataclass
class Suit:
    key: str
    label: str
    ranks: list
    names: dict
    run: object           # 'line' | 'cycle' | 'none' | [[rank...], ...]
    numeric: bool
    nxt: list = None      # 「下一张」的循环，用于宝牌、翻牌百搭；None 表示按 run 或整个花色
    def after(self, rank):
        """顺着走一步，到头回到本段开头：9 -> 1，北 -> 东，中 -> 白。写了 next 而里面没有这个数字时是 None。"""
        if self.nxt is not None and not any(rank in c for c in self.nxt): return None
        seg = next((c for c in self.nxt or (self.run if isinstance(self.run, list) else []) if rank in c), self.ranks)
        return seg[(seg.index(rank) + 1) % len(seg)]
    def nexts(self, rank):
        if self.run == 'none': return []
        if self.run in ('line', 'cycle'):
            i = self.ranks.index(rank)
            if i + 1 < len(self.ranks): return [self.ranks[i + 1]]
            return [self.ranks[0]] if self.run == 'cycle' else []
        return [c[c.index(rank) + 1] for c in self.run if rank in c and c.index(rank) + 1 < len(c)]

@dataclass
class BlockType:
    name: str
    insts: list           # 每个实例是升序的牌种下标元组
    fulu: bool            # 只能由鸣牌得到
    endless: bool = False # same(4..)：张数没有上限，insts 里只有最少张数的
    def fits(self, inst) -> bool:
        """这些牌（升序的下标）能不能组成这种面子"""
        return inst in self.insts or self.endless and len(set(inst)) == 1 and len(inst) > len(self.insts[0]) and inst[:len(self.insts[0])] in self.insts
    def candidates(self, have):
        """have 是每种牌有几张。没有上限的面子，按实际有的张数给出各种长度。"""
        yield from self.insts
        if self.endless:
            for i, *more in self.insts:
                for n in range(len(more) + 2, have[i] + 1): yield (i,) * n

@dataclass
class Shape:
    name: str
    terms: list           # [(面子名列表, 最少, 最多或 None)]
    closed: bool
    distinct: bool
    special: tuple = None

@dataclass
class Yaku:
    name: str
    group: str
    value: Expr
    cond: Expr
    no: list
    no_except: list
    no_all: bool
    fallback: bool = False  # 没有别的番种（附加番除外）时才计，例如无番和
    bonus: bool = False   # 附加番：计入总分，但不能靠它起和（宝牌）

@dataclass
class Action:
    name: str
    window: str
    prio: int
    multi: bool
    who: str
    cond: Expr
    effects: list
    auto: bool = False
    @cached_property
    def flags(self) -> set:
        """这个行动会立下的状态名"""
        return {n.args[0].value for e in self.effects for n in ast.walk(e.tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == 'flag' and n.args and isinstance(n.args[0], ast.Constant)}

@dataclass
class Choice:
    """开局前可以选的选项。values 是写在规则里的各个值，第一个是规则自己的默认值，配置文件可以另定默认值。"""
    name: str
    values: list
    doc: str
    files: dict           # {值: 选了它时另外叠加的规则文件}
    where: str = ''
    def find(self, v):
        """把「开」「3」这样的文字、True / False 或数字变成这个选项的值。"""
        if isinstance(v, str): v = halfwidth(v).strip()
        for x in self.values:
            if v == show_value(x) or type(v) is type(x) and v == x or type(v) is int and str(v) == str(x): return x
        raise RuleError(f'选项「{self.name}」没有「{show_value(v)}」，可以选：{" ".join(map(show_value, self.values))}')

def show_value(v): return {True: '开', False: '关'}[v] if isinstance(v, bool) else str(v)
def read_value(s): return {'开': True, '关': False}[s] if s in ('开', '关') else int(s) if re.fullmatch(r'-?\d+', s) else s

@dataclass
class Rule:
    name: str
    raw: dict
    options: dict = field(default_factory=dict)     # {选项名: Choice}
    chosen: dict = field(default_factory=dict)      # {选项名: 这次选的值}
    suits: dict = field(default_factory=dict)
    kinds: list = field(default_factory=list)
    wild: set = field(default_factory=set)
    digest: str = ''
    about: str = ''       # 一行介绍，创建房间时显示
    default: str = ''     # 选项全部用第一个值时叫什么规则，例如 雀魂规则
    blocks: dict = field(default_factory=dict)
    shapes: dict = field(default_factory=dict)
    units: list = field(default_factory=list)
    exclusive: list = field(default_factory=list)   # 出现这种单位的番种时，只计带这种单位的
    yaku: list = field(default_factory=list)
    score: dict = field(default_factory=dict)
    setup: dict = field(default_factory=dict)
    actions: dict = field(default_factory=dict)
    triggers: list = field(default_factory=list)
    pay: list = field(default_factory=list)
    lets: dict = field(default_factory=dict)
    defs: dict = field(default_factory=dict)
    consts: dict = field(default_factory=dict)
    by_name: dict = field(default_factory=dict)
    ops: list = field(default_factory=list)       # 每局开始时依次计算：('let'|'count'|'change'|'mark', 目标, 表达式)
    wild_expr: object = None
    wild_limits: list = field(default_factory=list)   # [(哪些牌, 能代替什么)]，每次用时计算
    use: list = field(default_factory=list)
    draw: 'Draw' = None

SECTIONS = ('options', 'tiles', 'blocks', 'shapes', 'def', 'yaku', 'score', 'setup', 'actions', 'on', 'pay', 'match', 'draw')

def split_top(s, sep):
    """在括号外按 sep 切开。"""
    out, depth, cur, i = [], 0, '', 0
    while i < len(s):
        c = s[i]
        depth += c in '([{'; depth -= c in ')]}'
        if depth == 0 and s.startswith(sep, i):
            out.append(cur); cur = ''; i += len(sep); continue
        cur += c; i += 1
    return [x.strip() for x in out + [cur]]

def find_file(base, name):
    """base 是一个目录或几个目录，前面的优先。"""
    for b in base if isinstance(base, (list, tuple)) else [base]:
        if (p := pathlib.Path(b) / f'{name}.maj').exists(): return p

def read(text, base, seen=(), raw=None, loaded=None):
    """文本 -> {section: {key: (body, group, line)}}，保持顺序。给了 raw 就接着往里面加。
    loaded 是已经读过的文件，再次 extends 时跳过，这样选项叠加的文件不会把前面的改动冲掉。"""
    raw = {s: {} for s in (*SECTIONS, 'use')} if raw is None else raw
    sec, group, name = None, None, None
    loaded = set() if loaded is None else loaded; tag = seen[-1] if seen else ''
    last = None
    for no, line in enumerate(text.splitlines(), 1):
        orig, line = line, re.sub(r'(^|\s)#.*$', '', halfwidth(line)).rstrip()
        if not line.strip(): continue
        indent, s = len(line) - len(line.lstrip()), line.strip()
        for a, b in ZH_HEAD.items():
            if s.startswith(a): s = b + s[len(a):]
        if s.startswith('use '): raw['use'].update(dict.fromkeys(s[4:].replace(',', ' ').split())); continue
        if s.startswith('rule '): name = s[5:].strip(); continue
        if s.startswith(('about ', 'default ')): continue                     # 在 loads 里读，不带给继承它的规则
        if s.startswith('extends '):
            f = s[8:].strip()
            if f in seen: raise RuleError(f'extends 成环：{f}')
            if f in loaded: continue
            if not (p := find_file(base, f)): raise RuleError(f'第 {no} 行：找不到 {f}.maj')
            loaded.add(f); read(p.read_text('utf-8'), base, (*seen, f), raw, loaded)
            continue
        if m := re.fullmatch(r'\[(\w+)\]', s):
            sec, group, last = ZH_SEC.get(m[1], m[1]), None, None
            if sec not in raw: raise RuleError(f'第 {no} 行：没有 [{sec}] 这一节')
            continue
        if sec is None: raise RuleError(f'第 {no} 行：还没有写 [节名]')
        if indent > (4 if group else 0) and last or (indent and not group and last):
            b, g, l = raw[sec][last]; raw[sec][last] = (b + ' ' + s, g, l); continue
        if indent == 0: group = None
        if s.startswith('delete '):
            for k in s[7:].split():
                hit = [x for x in raw[sec] if x == k or raw[sec][x][1] == k]
                if not hit: raise RuleError(f'第 {no} 行：delete 的 {k} 不存在')
                for x in hit: del raw[sec][x]
            last = None; continue
        if sec == 'yaku' and s.endswith(':') and '=' not in s:
            group, last = s[:-1].strip(), None; continue
        if sec in ('actions', 'on', 'pay'):
            m = re.match(r'(\S+)\s*(.*)', s); key, body = m[1], m[2]
            if sec == 'on': key = f'{key}#{tag}{no}' if key.startswith('@') else key
        elif '=' in s:
            key, body = (x.strip() for x in s.split('=', 1))
        else: raise RuleError(f'第 {no} 行：看不懂：{s}')
        if sec == 'options' and ':' in line:               # 说明是给人看的，保留原来的标点
            i = line.index(':') + 1; body = line[line.index('=') + 1:i].strip() + orig[i:len(line)]
        w = key.split(None, 1); zk = ZH_KEY.get(sec, {})
        if w[0] in zk and (len(w) == 1 or sec in ('tiles', 'draw')): key = ' '.join([zk[w[0]], *w[1:]])
        if sec == 'tiles' and ' ' in key and key.split()[0] not in ('count', 'mark', 'let', 'change', 'wild'):
            key, label = key.split(None, 1); body = f'{label} | {body}'
        if sec == 'yaku' and key in raw[sec] and group is None:
            old, g, _ = raw[sec][key]                       # 只改分值时保留原来的条件
            if ':' not in body and ' ; ' not in body:
                body = body + ' : ' + split_top(old, ':')[1]
            raw[sec][key] = (body, g, no)
        else:
            raw[sec].pop(key, None) if sec == 'on' else None
            raw[sec][key] = (body, group, no)
        last = key
    return name, raw

def read_options(raw, given):
    """[options] 一节：花牌 = 关 开 : 说明 ; 开=文件名。返回 ({名字: Choice}, {名字: 选中的值})。"""
    out, chosen = {}, {}
    for key, (body, _, no) in raw['options'].items():
        where = f'第 {no} 行 选项 {key}'
        if not re.fullmatch(r'[^\W\d]\w*', key): raise RuleError(f'{where}：选项名只能是一个词')
        head, *opt = split_top(body, ';'); vals, _, doc = head.partition(':')
        c = Choice(key, [read_value(x) for x in vals.split()], doc.strip(), {}, where)
        if not c.values: raise RuleError(f'{where}：没有写可以选的值')
        for o in opt:
            v, eq, f = (x.strip() for x in o.partition('='))
            if not eq: raise RuleError(f'{where}：叠加规则文件的写法是「值=文件名」')
            c.files[c.find(v)] = f
        out[key] = c; chosen[key] = c.find(given[key]) if key in given else c.values[0]
    return out, chosen

def load(path, options=None, base=None):
    """options 是 {选项名: 值}，没给的用规则里的默认值。base 是找 extends 和叠加文件的目录，缺省是文件所在的目录。"""
    p = pathlib.Path(path)
    return loads(p.read_text('utf-8'), base or p.parent, options, p.stem)

def loads(text, base='.', options=None, stem=''):
    given, loaded = options or {}, {stem} - {''}
    name, raw = read(text, base, (stem,) if stem else (), None, loaded)
    while True:                               # 选中的值可以叠加文件，叠加的文件里又可以有选项
        opts, chosen = read_options(raw, given)
        f = next((f for k, c in opts.items() if (f := c.files.get(chosen[k])) and f not in loaded), None)
        if f is None: break
        if not (p := find_file(base, f)): raise RuleError(f'找不到选项要用的 {f}.maj')
        loaded.add(f); read(p.read_text('utf-8'), base, (f,), raw, loaded)
    if bad := [k for k in given if k not in opts]: raise RuleError(f'规则「{name}」没有选项「{bad[0]}」，现有：{" ".join(opts) or "无"}')
    digest = hashlib.sha256(repr((OPTIONS_VERSION, {**raw, 'draw': None}, chosen)).encode()).hexdigest()[:16]      # 含继承来的内容和选项；怎么画不影响对局，不算在内
    r = Rule(name or '未命名', raw, opts, chosen)
    r.digest = digest
    if m := re.search(r'^(?:about|介绍)\s+(.+)$', text, re.M): r.about = m[1].strip()
    if m := re.search(r'^(?:default|默认)\s+([^#\n]+)', text, re.M): r.default = m[1].strip()
    try:
        build(r)
    except ExprError as e:
        raise RuleError(str(e)) from None
    return r

def build(r):
    raw = r.raw
    # ---- 选项：在所有表达式里都是现成的名字，值里的词也可以直接写 ----
    from . import lib
    r.use = list(raw['use'])
    for u in r.use:
        if u not in lib.LIBS: raise RuleError(f'没有名为 {u} 的函数库，现有：{" ".join(lib.LIBS)}')
        r.consts.update(lib.LIBS[u].pure)
    taken = {*ZH_ALL, *ZH_ALL.values(), *BASE_NAMES, *r.consts, *(n for u in r.use for n in lib.LIBS[u].funcs),
             *(k.split('(')[0] for sec in ('def', 'blocks', 'shapes') for k in raw[sec]), *(k.split()[0] for k in raw['tiles'])}
    for n in r.chosen:
        if n in taken: raise RuleError(f'{r.options[n].where}：{n} 已经是别的东西的名字，请换一个')
    r.consts.update(r.chosen)
    fixed = lambda e: e.names <= set(r.chosen) | BASE_NAMES         # 只由选项决定的数值，读规则时就算好
    # ---- 牌 ----
    for key, (body, _, no) in raw['tiles'].items():
        if ' ' in key or key == 'wild': continue
        label, spec = body.split('|', 1) if '|' in body else (key, body)
        spec, *opt = [ZH_OPT.get(x.strip(), x.strip()) for x in spec.split(';')]
        spec = re.sub(r'\s+各(?=[\d(])', ' x', spec)
        m = re.fullmatch(r'(.+?)\s+x(\d+|\(.+\))', spec)
        if not m: raise RuleError(f'第 {no} 行：牌的写法是「m 万 = 1..9 x4」')
        body2, ce = m[1], m[2]; copies = int(ce) if ce.isdigit() else 0
        if not ce.isdigit():
            if fixed(e := Expr(ce, (), f'第 {no} 行')): copies = max(0, int(e(Env(r))))      # 选项关掉的牌是公开信息，不算听牌
            else: r.ops.append(('count', ('suit', key), e))
        if mm := re.fullmatch(r'(-?\d+)\.\.(-?\d+)', body2):
            ranks = list(range(int(mm[1]), int(mm[2]) + 1)); names = {}; numeric = True
        else:
            ns = body2.split(); ranks = list(range(1, len(ns) + 1)); names = dict(zip(ranks, ns)); numeric = False
        run, nxt = 'line' if numeric else 'none', None; inv = {v: k for k, v in names.items()}
        chain = lambda s: [[inv.get(x) or int(x) for x in c.split('-')] for c in s.split(',')]
        for o in opt:
            if o in ('run=cycle', 'run=none', 'run=line'): run = o[4:]
            elif o.startswith(('run=', '顺=')):
                run = chain(o.split('=', 1)[1])
            elif o.startswith(('next=', '下一张=')): nxt = chain(o.split('=', 1)[1])
            else: raise RuleError(f'第 {no} 行：不认识的选项 {o}')
        r.suits[key] = Suit(key, label.strip(), ranks, names, run, numeric, nxt)
        for k in ranks:
            nm = names.get(k) or (f'{k}{key}' if 0 <= k <= 9 else f'({k}){key}')
            kd = Kind(len(r.kinds), key, k, nm, copies)
            r.kinds.append(kd); r.by_name[nm] = kd; r.by_name[f'{k}{key}' if 0 <= k <= 9 else f'({k}){key}'] = kd
    r.consts.update({s: s for s in r.suits})
    r.consts['numsuits'] = [s.key for s in r.suits.values() if s.numeric]
    r.consts['ranks'] = sorted({k.rank for k in r.kinds if r.suits[k.suit].numeric})
    r.consts['lo'] = {s.key: s.ranks[0] for s in r.suits.values()}
    r.consts['hi'] = {s.key: s.ranks[-1] for s in r.suits.values()}
    r.consts['kinds'] = r.kinds
    at = {(k.suit, k.rank): k for k in r.kinds}
    r.consts['succ'] = lambda k: at.get((k.suit, r.suits[k.suit].after(k.rank)))
    limits = set()
    for key, (body, _, no) in raw['tiles'].items():
        op, _, tgt = key.partition(' '); where = f'第 {no} 行 {key}'
        if op not in ('count', 'mark', 'wild', 'let', 'change') or (op != 'wild' and not tgt): continue
        def target(x):            # 牌名直接写，或者写每局变量、表达式
            try: return ('tiles', parse_tiles(r, x))
            except RuleError: return ('expr', Expr(x, (), where))
        if op == 'let': r.ops.append(('let', tgt, Expr(body, (), where)))
        elif op == 'mark':
            for item in body.split(','):
                t, n = item.rsplit(' x', 1); r.ops.append((op, (tgt, target(t)), Expr(n, (), where)))
        elif op == 'wild' and tgt:                # 只能代替某些牌的百搭：wild 花 = 123456789m，或写表达式，t 是这张百搭
            who, (k, v) = target(tgt), target(body)
            if who[0] == k == 'tiles': limits |= {(x.idx, tuple(sorted({y.idx for y in v}))) for x in who[1]}
            else: r.wild_limits.append((who, v if k == 'expr' else (lambda env, v=v: v)))
        elif op == 'wild':
            k, v = target(body)
            if k == 'tiles': r.wild, r.wild_expr = {x.idx for x in v}, None
            else: r.wild, r.wild_expr = set(), v
        elif op == 'count' and target(tgt)[0] == 'tiles' and fixed(e := Expr(body, (), where)):
            for k in target(tgt)[1]: k.copies = max(0, int(e(Env(r))))
        else: r.ops.append((op, target(tgt), Expr(body, (), where)))
    r.wild |= limits
    # ---- 函数与变量 ----
    for c in r.options.values():                      # 选项的值是词时，也可以不加引号直接写
        for v in c.values:
            if isinstance(v, str) and v not in taken: r.consts.setdefault(v, v)
    for sec in ('def', 'blocks', 'shapes'):
        for key, (_, _, no) in raw[sec].items():
            if (n := key.split('(')[0]) in ZH_ALL or n in ZH_ALL.values(): raise RuleError(f'第 {no} 行：{n} 是内置名字，请换一个')
    for key, (body, _, no) in raw['def'].items():
        if m := re.fullmatch(r'(\w+)\((.*)\)', key):
            r.defs[m[1]] = ([p.strip() for p in m[2].split(',') if p.strip()], Expr(body, (), f'第 {no} 行 {key}'))
        else:
            r.lets[key] = Expr(body, (), f'第 {no} 行 {key}')
    # ---- 面子 ----
    for key, (body, _, no) in raw['blocks'].items():
        spec, *opt = [ZH_OPT.get(x.strip(), x.strip()) for x in body.split(';')]
        spec = re.sub(r'^(\w+)\(', lambda m: ZH_FN.get(m[1], m[1]) + '(', spec)
        endless = bool(re.match(r'same\(\s*\d+\s*\.\.\s*[,)]', spec))
        if endless and 'fulu' not in opt: raise RuleError(f'第 {no} 行：张数没有上限的面子只能由鸣牌得到，请加上 ; fulu')
        r.blocks[key] = BlockType(key, instances(r, spec, no), 'fulu' in opt, endless)
        r.consts[key] = key
    # ---- 和牌型 ----
    for key, (body, _, no) in raw['shapes'].items():
        spec, *opt = [ZH_OPT.get(x.strip(), x.strip()) for x in body.split(';')]
        spec = re.sub(r'^(\w+)\(', lambda m: ZH_FN.get(m[1], m[1]) + '(', spec) if re.match(r'(特判|special)\(', spec) else spec
        if m := re.fullmatch(r'special\((.+)\)', spec):
            from . import special
            fn, *a = split_top(m[1], ',')
            if fn not in special.SHAPES: raise RuleError(f'第 {no} 行：没有名为 {fn} 的特判，现有：{" ".join(special.SHAPES)}')
            r.shapes[key] = Shape(key, [], 'closed' in opt, False, (special.SHAPES[fn], [x.strip() for x in a], fn in special.INSTANT)); r.consts[key] = key
            continue
        terms = []
        for t in split_top(spec, '+'):
            m = re.fullmatch(r'\(?([\w|\s]+?)\)?\s*(?:\*\s*(n|\d+(?:\.\.(?:\d+|n))?))?', t)
            if not m: raise RuleError(f'第 {no} 行：和牌型看不懂：{t}')
            types = [x.strip() for x in m[1].split('|')]
            for x in types:
                if x not in r.blocks: raise RuleError(f'第 {no} 行：没有定义面子 {x}')
            c = m[2] or '1'
            if c == 'n': lo, hi = 0, None
            elif '..' in c:
                a, b = c.split('..'); lo, hi = int(a), None if b == 'n' else int(b)
            else: lo = hi = int(c)
            terms.append((types, lo, hi))
        r.shapes[key] = Shape(key, terms, 'closed' in opt, 'distinct' in opt)
        r.consts[key] = key
    # ---- 番种 ----
    for key, (body, _, no) in raw['score'].items():
        if key == 'units': r.units = body.split()
        if key == 'exclusive': r.exclusive = body.split()
    for key, (body, g, no) in raw['yaku'].items():
        parts = split_top(body, ';'); vc = split_top(parts[0], ':')
        y = Yaku(key, g or key, Expr(vc[0], r.units, f'第 {no} 行 {key}'),
                 Expr(vc[1] if len(vc) > 1 else 'True', r.units, f'第 {no} 行 {key}'), [], [], False)
        for o in parts[1:]:
            for a, b in (('不计 ', 'no '), ('不计* ', 'no * '), ('不计*', 'no *')):
                if o.startswith(a): o = (b + o[len(a):]).replace('除了', 'except'); break
            if o.startswith('no *'):
                y.no_all = True; y.no_except = o[4:].replace('except', '').split()
            elif o.startswith('no '): y.no = o[3:].split()
            elif o in ('bonus', '附加'): y.bonus = True
            elif o in ('fallback', '垫底'): y.fallback = True
            else: raise RuleError(f'第 {no} 行：不认识的选项 {o}')
        r.yaku.append(y)
        r.consts.setdefault(key, key)
    names = {y.name for y in r.yaku} | {y.group for y in r.yaku}
    for y in r.yaku:
        for n in y.no + y.no_except:
            if n not in names: raise RuleError(f'{y.name} 提到的 {n} 不存在')
    for sec in ('score', 'setup', 'match'):
        tgt = r.score if sec == 'score' else r.setup
        for key, (body, _, no) in raw[sec].items():
            if key not in ('units', 'exclusive'): tgt[key] = Expr(body, r.units, f'第 {no} 行 {key}')
    # ---- 流程 ----
    for sec in ('actions', 'on'):
        for key, (body, _, no) in raw[sec].items():
            body = (key.split('#')[0] + ' ' + body) if key.startswith('@') else body
            head, rest = split_top(body, ':')[0], ':'.join(split_top(body, ':')[1:])
            cond, eff = split_top(rest, '->')
            a = Action(key, 'turn', 0, False, 'any', Expr(cond or 'True', r.units, f'第 {no} 行 {key}'),
                       [Expr(x, r.units, f'第 {no} 行 {key}') for x in split_top(eff, ',')])
            for w in head.split():
                w = ZH_WIN.get(w, w)
                if w[0] == '@': a.window = ZH_WIN.get(w[1:], w[1:])
                elif re.fullmatch(r'p\d+', w): a.prio = int(w[1:])
                elif w == 'all': a.multi = True
                elif w == 'auto': a.auto = True
                elif w in ('next', 'any'): a.who = w
                else: raise RuleError(f'第 {no} 行：不认识的选项 {w}')
            if sec == 'on': r.triggers.append(a)
            else: r.actions[key] = a; r.consts.setdefault(key, key)
    for key, (body, _, no) in raw['pay'].items():
        m = re.match(r'(.+?)->(.+?)=(.+)', body)
        if not m: raise RuleError(f'第 {no} 行：支付的写法是「名 事件 : 谁 -> 谁 = 多少」')
        ev, who = m[1].split(':', 1)
        r.pay.append((key, ev.strip(), Expr(who, r.units, f'第 {no} 行'), Expr(m[2], r.units, f'第 {no} 行'), Expr(m[3], r.units, f'第 {no} 行 {key}')))
    r.draw = read_draw(r, raw['draw'])

@dataclass
class Draw:
    """[画图]：图片界面的画法，全部可以不写。表达式只能用看图的人知道的信息。"""
    tile: dict = field(default_factory=dict)      # {花色: ('图', 目录名) 或 ('文字', 颜色)}
    mark: dict = field(default_factory=dict)      # {标记: ('图', 文件名前缀) 或 ('角标', 字, 颜色)}
    corner: list = field(default_factory=list)    # [(名字, 条件, 颜色)]，条件里 t 是牌种
    tint: list = field(default_factory=list)      # 同 corner，整张牌染上颜色
    stack: Expr = None                            # 后来加上去的牌：叠放 或 并排，b 是那组副露
    row: int = 6                                  # 牌河每行几张
    center: list = None                           # [内置的词 或 (文字, 表达式)]
    sum: list = None                              # 结算时写哪些单位
    label: list = None                            # 名字旁边写哪些状态
COLORS = {'黑': '000000', '白': 'ffffff', '红': 'c8281e', '黄': 'ffb400', '橙': 'c2711c', '绿': '1f9a4d', '蓝': '1c3f9e', '紫': '7a3fa0', '灰': '808080'}
DRAW_NAMES = {'t', 'b', 'seat', 'seen', 'indicators', 'wall', 'pot', 'dealer', 'turns', 'scores', 'wildkinds', 'plus', '叠放', '并排'}
CENTER_WORDS = ('余牌', '供托', '指示牌')

def read_draw(r, raw):
    d = Draw()
    def expr(s, where):
        e = Expr(s, r.units, where)
        if bad := e.names - DRAW_NAMES - BASE_NAMES - {*r.consts, *r.defs, 'passed', 'honba'}:
            raise RuleError(f'{where}：画图时不能用 {"、".join(sorted(bad))}，只能用看图的人知道的信息')
        return e
    for key, (body, _, no) in raw.items():
        where = f'第 {no} 行 [画图] {key}'; op, _, name = key.partition(' '); name = name.strip(); w = body.split()
        if op in ('tile', 'mark') and name:
            if op == 'tile' and name not in r.suits: raise RuleError(f'{where}：没有花色 {name}')
            if w[0] == '图' and len(w) == 2: v = ('图', w[1])
            elif op == 'tile' and w[0] == '文字' and len(w) <= 2: v = ('文字', w[1] if len(w) > 1 else '黑')
            elif op == 'mark' and w[0] == '角标' and 2 <= len(w) <= 3: v = ('角标', w[1], w[2] if len(w) > 2 else '红')
            else: raise RuleError(f'{where}：看不懂 {body}')
            getattr(d, op)[name] = v
        elif op in ('corner', 'tint') and name:
            cond, *color = split_top(body, ':')
            if len(color) != 1: raise RuleError(f'{where}：写法是「{"角标" if op == "corner" else "滤镜"} 名 = 条件 : 颜色」')
            getattr(d, op).append((name, expr(cond, where), color[0]))
        elif op == 'stack': d.stack = expr(body, where)
        elif op == 'row' and body.isdigit() and int(body) > 0: d.row = int(body)
        elif op == 'center':
            d.center = []
            for part in split_top(body, ','):
                text, eq, e = part.partition('=')
                if eq: d.center.append((text.strip(), expr(e, where))); continue
                if bad := [x for x in part.split() if x not in CENTER_WORDS]: raise RuleError(f'{where}：没有「{bad[0]}」，可以写 {" ".join(CENTER_WORDS)}，或者「文字 = 表达式」')
                d.center += part.split()
        elif op in ('sum', 'label'): setattr(d, op, w)
        else: raise RuleError(f'{where}：看不懂')
    colors = [v[-1] for v in (*d.tile.values(), *d.mark.values()) if v[0] != '图'] + [c for *_, c in d.corner + d.tint]
    if bad := [c for c in colors if c not in COLORS and not re.fullmatch('[0-9a-fA-F]{6}', c)]: raise RuleError(f'[画图] 没有颜色 {bad[0]}，可以写 {" ".join(COLORS)}，或者六位的 ffb400')
    return d

def parse_tiles(r, s):
    """123m(10)m东东 -> 牌种列表"""
    out, nums, i, s = [], [], 0, s.replace(' ', '')
    names = sorted((n for n in r.by_name if not n[0].isdigit() and n[0] != '('), key=len, reverse=True)
    while i < len(s):
        if s[i].isdigit(): nums.append(int(s[i])); i += 1
        elif m := re.match(r'\((-?\d+)\)', s[i:]): nums.append(int(m[1])); i += len(m[0])
        elif s[i] in r.suits and nums:
            for n in nums:
                k = f'{n}{s[i]}' if 0 <= n <= 9 else f'({n}){s[i]}'
                if k not in r.by_name: raise RuleError(f'这个规则里没有 {k}')
                out.append(r.by_name[k])
            nums = []; i += 1
        else:
            for n in names:
                if s.startswith(n, i): out.append(r.by_name[n]); i += len(n); break
            else: raise RuleError(f'看不懂的牌：{s[i:]}')
    if nums: raise RuleError(f'数字后面缺少花色：{s}')
    return out

def instances(r, spec, no):
    m = re.fullmatch(r'(run|same|each|tiles)\((.*)\)', spec)
    if not m: raise RuleError(f'第 {no} 行：面子只能是 run / same / each / tiles：{spec}')
    fn, args = m[1], split_top(m[2], ',')
    def ok(k, src):
        e = Env(r, t=k, suit=k.suit, rank=k.rank)
        return bool(Expr(src, (), f'第 {no} 行')(e))
    out = set()
    if fn == 'same':
        a, _, b = args[0].partition('..'); flt = args[1] if len(args) > 1 else 'True'       # same(4..7)：4 到 7 张都可以；same(4..)：4 张以上都可以
        out = {(k.idx,) * n for k in r.kinds if ok(k, flt) for n in range(int(a), int(b or a) + 1)}
    elif fn == 'each':
        out = {tuple(sorted(k.idx for k in r.kinds if ok(k, args[0])))}
    elif fn == 'run':
        n = int(args[0]); step = 1; flt = 'True'
        for a in args[1:]:
            if a.startswith('step='): step = int(a[5:])
            else: flt = a
        idx = {(k.suit, k.rank): k.idx for k in r.kinds}
        for k in r.kinds:
            paths = [[k.rank]]
            for _ in range(n - 1):
                nxt = []
                for p in paths:
                    ends = [p[-1]]
                    for _ in range(step): ends = [y for x in ends for y in r.suits[k.suit].nexts(x)]
                    nxt += [p + [y] for y in ends if y not in p]
                paths = nxt
            for p in paths:
                out.add(tuple(sorted(idx[k.suit, x] for x in p)))
        out = {t for t in out if all(ok(r.kinds[i], flt) for i in t)}
    else:   # tiles(i a, i+1 b, i+2 c)：i 是任意数字，a b c 是互不相同的数牌花色
        items = [a.rsplit(None, 1) for a in args]
        vs = sorted({v for _, v in items if v not in r.suits})
        idx = {(k.suit, k.rank): k.idx for k in r.kinds}
        ex = [(Expr(e, (), f'第 {no} 行'), v) for e, v in items]
        for perm in itertools.permutations(r.consts['numsuits'], len(vs)):
            asg = dict(zip(vs, perm))
            for i in (r.consts['ranks'] if any('i' in e.names for e, _ in ex) else [0]):
                ks = [idx.get((asg.get(v, v), e(Env(r, i=i)))) for e, v in ex]
                if None not in ks: out.add(tuple(sorted(ks)))
    if not out: raise RuleError(f'第 {no} 行：{spec} 在这副牌里一个也组不出来')
    return sorted(out)
