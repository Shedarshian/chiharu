"""写死的特判牌型。函数收到 (规则, 手牌, 副露, 参数…)，返回拆法列表：[(块名, 牌种下标元组, 百搭数), …] 的列表；空列表是不成立。
规则文件里写：南北战争 = special(南北战争) ; closed"""
import itertools
from collections import Counter

SHAPES, INSTANT = {}, set()
def shape(name, instant=False):
    """instant：只在第一巡成立，不影响听牌。"""
    def deco(f):
        SHAPES[name] = f
        if instant: INSTANT.add(name)
        return f
    return deco

def whole(name, hand): return [((name, tuple(sorted(k.idx for k in hand)), 0),)]

@shape('组合龙')
def knitted(rule, hand, melds, *_):
    """147、258、369 分属三种花色，其余是一组面子加雀头。"""
    n = rule.consts['numsuits']; have = Counter(k.idx for k in hand); at = {(k.suit, k.rank): k.idx for k in rule.kinds}; out = []
    for perm in itertools.permutations(n, 3):
        need = [at.get((s, r)) for i, s in enumerate(perm) for r in (1 + i, 4 + i, 7 + i)]
        if None in need or any(not have[i] for i in need): continue
        left = sorted(i for i, c in (have - Counter(need)).items() for _ in range(c)); body = left
        k = lambda i: rule.kinds[i]
        for h in sorted(set(left)):
            if left.count(h) < 2: continue
            r = list(left); r.remove(h); r.remove(h)
            if not r and len(melds) == 1: out.append((('龙', tuple(sorted(need)), 0), ('头', (h, h), 0)))
            elif len(r) == 3 and not melds:
                if r[0] == r[2]: out.append((('龙', tuple(sorted(need)), 0), ('刻', tuple(r), 0), ('头', (h, h), 0)))
                elif k(r[0]).suit == k(r[2]).suit and rule.suits[k(r[0]).suit].numeric and k(r[1]).rank == k(r[0]).rank + 1 and k(r[2]).rank == k(r[0]).rank + 2:
                    out.append((('龙', tuple(sorted(need)), 0), ('顺', tuple(r), 0), ('头', (h, h), 0)))
    return out

@shape('十三不靠')
def unlinked(rule, hand, melds, *_):
    """14 张各不相同；数牌三种花色分别只取 147、258、369 中的一组，其余是字牌。"""
    if melds or len(hand) != 14 or len(set(hand)) != 14: return []
    n = rule.consts['numsuits']; seen = {}
    for k in hand:
        if k.suit in n:
            if not 1 <= k.rank <= 9 or seen.setdefault(k.suit, k.rank % 3) != k.rank % 3: return []
    return whole('十三不靠', hand) if len(set(seen.values())) == len(seen) else []

def _apart(rule, hand):
    n = rule.consts['numsuits']; c = Counter(hand)
    near = any(a.suit == b.suit and a.suit in n and 0 < b.rank - a.rank <= 2 for a in c for b in c)
    return c, near
@shape('十三不塔', instant=True)
def shisanputa(rule, hand, melds, *_):
    """第一巡：只有一个对子，没有面子和搭子。"""
    c, near = _apart(rule, hand)
    return whole('十三不塔', hand) if not melds and len(hand) == 14 and not near and sorted(c.values())[-2:] == [1, 2] else []
@shape('十三无靠', instant=True)
def shisanuushii(rule, hand, melds, *_):
    """第一巡：没有对子、面子和搭子。"""
    c, near = _apart(rule, hand)
    return whole('十三无靠', hand) if not melds and len(hand) == 14 and not near and max(c.values()) == 1 else []

@shape('南北战争')
def civil_war(rule, hand, melds, color='任意'):
    """南南南北北北，数牌 1861 和 1865，各自同一花色。参数：任意、同色、两色。"""
    n = rule.consts['numsuits']; have = Counter((k.suit, k.rank) for k in hand); names = Counter(k.name for k in hand)
    if melds or len(hand) != 14 or names['南'] != 3 or names['北'] != 3: return []
    for a in n:
        for b in n:
            if color == '同色' and a != b or color == '两色' and a == b: continue
            need = Counter([(a, 1), (a, 8), (a, 6), (a, 1), (b, 1), (b, 8), (b, 6), (b, 5)])
            if need == Counter({x: c for x, c in have.items() if x[0] in n}): return whole('南北战争', hand)
    return []
