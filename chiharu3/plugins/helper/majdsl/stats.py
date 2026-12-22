"""统计：每局结束时生成一条记录，再由记录累加出每个人在每种规则下的数据。

只存每局记录，累计值随时可以从记录重算，所以以后想增加统计项目时旧数据也能用上。
"""
from collections import Counter

def summarize(g, before):
    """g 是结束的牌局，before 是开局时各家分数。返回可以直接存成 JSON 的一条记录。"""
    acts = [Counter() for _ in g.players]
    for x in g.log:
        if x[0] in g.rule.actions: acts[x[1]][x[0]] += 1
    wins = [dict(seat=s, src=src, total=int(r.total), turn=len(g.players[s].discarded), yaku=[[n, str(v)] for n, v in r.yaku]) for s, src, r in g.wins]
    return dict(rule=g.rule.name, digest=g.rule.digest, ending=g.over, dealer=g.dealer, wins=wins,
                delta=[p.score - b for p, b in zip(g.players, before)], actions=[dict(a) for a in acts],
                open=[any(m.open for m in p.melds) for p in g.players], ready=[bool(g.waits(p)) for p in g.players])

class Tally:
    """一个人在一种规则下的累计。"""
    def __init__(self): self.n, self.c, self.yaku, self.actions, self.best = 0, Counter(), Counter(), Counter(), None
    def add(self, rec, seat):
        self.n += 1; c = self.c
        c['得分'] += rec['delta'][seat]; c['副露局'] += rec['open'][seat]; self.actions.update(rec['actions'][seat])
        won = [w for w in rec['wins'] if w['seat'] == seat]
        for w in won:
            w = dict(w, gain=rec['delta'][seat])        # 实际收到的分，日麻的 total 只是基本点
            c['和牌'] += 1; c['自摸'] += w['src'] is None; c['和牌巡数'] += w['turn']; c['和牌分'] += w['gain']
            self.yaku.update(n for n, _ in w['yaku'])
            if not self.best or w['total'] > self.best['total']: self.best = w
        c['放铳'] += len({id(rec) for w in rec['wins'] if w['src'] == seat})      # 一炮多响算一次
        if not rec['wins']: c['流局'] += 1; c['流局听牌'] += rec['ready'][seat]
    def show(self):
        r = lambda a, b: f'{a / b:.1%}' if b else '-'
        m = lambda a, b: f'{a / b:.1f}' if b else '-'
        c = self.c
        return {'局数': self.n, '总得分': c['得分'], '和牌率': r(c['和牌'], self.n), '自摸率': r(c['自摸'], c['和牌']), '放铳率': r(c['放铳'], self.n),
                '副露率': r(c['副露局'], self.n), '平均和牌分': m(c['和牌分'], c['和牌']), '平均和牌巡数': m(c['和牌巡数'], c['和牌']),
                '流局听牌率': r(c['流局听牌'], c['流局']), '常见番种': self.yaku.most_common(5), '最高一局': self.best and (self.best['gain'], [n for n, _ in self.best['yaku']])}

def tally(records, names):
    """records: [(记录, [每个座位是谁])] -> {(谁, 规则名): Tally}"""
    out = {}
    for rec, who in records:
        for s, w in enumerate(who):
            if w in names: out.setdefault((w, rec['rule']), Tally()).add(rec, s)
    return out
