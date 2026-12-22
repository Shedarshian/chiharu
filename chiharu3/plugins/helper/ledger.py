"""支出账本：分类、商户规则和每一笔支出，存在一个 SQLite 文件里。只管数据，不收发消息。"""
import datetime, re, sqlite3, unicodedata
from dataclasses import dataclass
from typing import NamedTuple

# 名字里的 / 表示下级分类，上级的合计包含下级
DEFAULT_CATEGORIES = ["饮食", "日用品", "住居", "推活", "推活/live", "推活/谷子", "游戏"]
# 什么都卖的商户，不自动归类，每次都询问。可以用 set_rule 改掉
ALWAYS_ASK = ["AMAZON", "アマゾン"]
RESERVED = re.compile(r"\d+|不计入|代付|每次.*|清除", re.S)

SCHEMA = """
CREATE TABLE IF NOT EXISTS categories (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE
);
CREATE TABLE IF NOT EXISTS rules (
    merchant TEXT PRIMARY KEY,      -- 经 normalize 处理
    is_keyword INTEGER NOT NULL,    -- 1: 名字包含它就算，0: 名字相同才算
    category TEXT                   -- NULL: 每次都询问
);
CREATE TABLE IF NOT EXISTS expenses (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,           -- 来源，如 card_mail、manual
    source_id TEXT NOT NULL,        -- 在这个来源里的编号，用来去重
    date TEXT NOT NULL,             -- YYYY-MM-DD
    amount INTEGER NOT NULL,        -- 日元
    merchant TEXT NOT NULL,
    account TEXT NOT NULL,          -- 哪张卡
    status TEXT NOT NULL,           -- pending 待分类 / done 已计入 / excluded 不计入
    category TEXT,
    notified INTEGER NOT NULL DEFAULT 0,
    UNIQUE (source, source_id)
);
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS problems (
    source TEXT NOT NULL,
    source_id TEXT NOT NULL,
    PRIMARY KEY (source, source_id)
);
"""

class LedgerError(Exception):
    """内容可以直接回复给用户。"""

class Payment(NamedTuple):
    """各个来源统一成这个格式再交给账本。"""
    source: str
    source_id: str
    date: str
    amount: int
    merchant: str
    account: str

class Problem(NamedTuple):
    """来源里没能变成支出的东西，只提醒一次。"""
    source: str
    source_id: str
    text: str

class Rule(NamedTuple):
    merchant: str
    is_keyword: bool
    category: str | None

@dataclass
class Expense:
    id: int
    source: str
    source_id: str
    date: str
    amount: int
    merchant: str
    account: str
    status: str
    category: str | None
    notified: int

class Answer(NamedTuple):
    exclude: bool = False
    every_time: bool = False
    category: str | None = None
    keyword: str = ""

def normalize(text: str) -> str:
    "统一全角半角、大小写和空格，用来比较商户名"
    return " ".join(unicodedata.normalize("NFKC", text).upper().split())

class Ledger:
    def __init__(self, path: str):
        self.db = sqlite3.connect(path)
        self.db.executescript(SCHEMA)
        if not self.categories():
            with self.db:
                self.db.executemany("INSERT INTO categories (name) VALUES (?)",
                                    [(name,) for name in DEFAULT_CATEGORIES])

    @property
    def auto(self) -> bool:
        "是否自动读取各个来源，默认关闭"
        found = self.db.execute("SELECT value FROM settings WHERE name = 'auto'").fetchone()
        return bool(found and found[0])
    @auto.setter
    def auto(self, value: bool):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO settings VALUES ('auto', ?)", (value,))

    # 分类
    def categories(self) -> dict[int, str]:
        "{编号: 分类名}。编号不会变，新分类排在最后"
        return dict(self.db.execute("SELECT id, name FROM categories ORDER BY id"))
    def find_category(self, text: str) -> str:
        """text: 编号、分类名，或下级分类的最后一段（如 live）。"""
        key = normalize(text)
        categories = self.categories()
        if key.isdecimal() and int(key) in categories:
            return categories[int(key)]
        for name in categories.values():
            if normalize(name) == key:
                return name
        same = [name for name in categories.values() if normalize(name.rpartition("/")[2]) == key]
        if len(same) == 1:
            return same[0]
        if same:
            raise LedgerError(f"有几个分类都叫「{text}」，请写全名：" + "、".join(same))
        raise LedgerError(f"没有「{text}」这个分类。")
    def add_category(self, name: str) -> int:
        name = unicodedata.normalize("NFKC", name).strip()
        parent, _, leaf = name.rpartition("/")
        if not leaf or re.search(r"\s", name) or len(name) > 20 or "/" in parent \
                or any(RESERVED.fullmatch(part) for part in name.split("/")):
            raise LedgerError("分类名不能有空格，不能是纯数字或“不计入”“每次”等，最多20字、两级。")
        if name.startswith("/"):
            raise LedgerError("请写成 上级分类/名称，如 推活/谷子。")
        names = {normalize(n): n for n in self.categories().values()}
        if normalize(name) in names:
            raise LedgerError(f"已经有「{names[normalize(name)]}」了。")
        if parent:
            if normalize(parent) not in names:
                raise LedgerError(f"没有「{parent}」这个分类，请先添加它。")
            name = f"{names[normalize(parent)]}/{leaf}"
        with self.db:
            return self.db.execute("INSERT INTO categories (name) VALUES (?)", (name,)).lastrowid or 0

    # 商户规则
    def rules(self) -> list[Rule]:
        return [Rule(m, bool(k), c) for m, k, c in self.db.execute(
            "SELECT merchant, is_keyword, category FROM rules ORDER BY category, merchant")]
    def find_rule(self, merchant: str) -> Rule | None:
        name = normalize(merchant)
        if not name:
            return None
        rules = self.rules()
        if same := next((r for r in rules if not r.is_keyword and r.merchant == name), None):
            return same
        if hits := [r for r in rules if r.is_keyword and r.merchant in name]:
            return max(hits, key=lambda r: len(r.merchant))
        return next((Rule(k, True, None) for k in ALWAYS_ASK if k in name), None)
    def set_rule(self, merchant: str, is_keyword: bool, category: str | None):
        with self.db:
            self.db.execute("INSERT OR REPLACE INTO rules VALUES (?, ?, ?)",
                            (normalize(merchant), is_keyword, category))
            # 还在等分类的同一家，按新规则归类
            for e in self.select("status = 'pending'"):
                if (rule := self.find_rule(e.merchant)) and rule.category:
                    self._set(e.id, "done", rule.category, notified=0)
    def remove_rule(self, merchant: str) -> bool:
        with self.db:
            return self.db.execute("DELETE FROM rules WHERE merchant = ?",
                                   (normalize(merchant),)).rowcount > 0

    # 支出
    def select(self, where: str = "1", *args) -> list[Expense]:
        return [Expense(*row) for row in self.db.execute(
            f"SELECT * FROM expenses WHERE {where} ORDER BY date, id", args)]
    def get(self, id: int) -> Expense:
        if not (found := self.select("id = ?", id)):
            raise LedgerError(f"没有 #{id} 这一笔。")
        return found[0]
    def _set(self, id: int, status: str, category: str | None, notified: int = 1):
        self.db.execute("UPDATE expenses SET status = ?, category = ?, notified = ? WHERE id = ?",
                        (status, category, notified, id))
    def _known(self, payment: Payment) -> bool:
        # INSERT OR IGNORE 会消耗编号，所以先查一遍
        return bool(self.select("source = ? AND source_id = ?", payment.source, payment.source_id))
    def add(self, payment: Payment):
        "记入一笔并按规则归类。已经记过的跳过"
        if self._known(payment):
            return
        rule = self.find_rule(payment.merchant)
        category = rule.category if rule else None
        with self.db:
            self.db.execute(
                "INSERT INTO expenses (source, source_id, date, amount, merchant, account, status, category)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (*payment, "done" if category else "pending", category))
    def add_done(self, payment: Payment, category: str) -> Expense | None:
        "直接计入指定的分类，不看也不改商户规则。已经记过的返回 None"
        if self._known(payment):
            return None
        with self.db:
            cur = self.db.execute(
                "INSERT INTO expenses (source, source_id, date, amount, merchant, account, status, category, notified)"
                " VALUES (?, ?, ?, ?, ?, ?, 'done', ?, 1)", (*payment, category))
        return self.get(cur.lastrowid or 0)
    def mark_notified(self, *ids: int):
        with self.db:
            self.db.executemany("UPDATE expenses SET notified = 1 WHERE id = ?", [(id,) for id in ids])
    def duplicates(self, e: Expense) -> list[Expense]:
        "同一天、同一张卡、金额相同的其他支出。同一笔可能先后收到两封邮件"
        return self.select("id < ? AND date = ? AND amount = ? AND status != 'excluded'"
                           " AND (account = ? OR account = '' OR ? = '')",
                           e.id, e.date, e.amount, e.account, e.account)
    def new_problems(self, problems: list[Problem]) -> list[Problem]:
        known = set(self.db.execute("SELECT source, source_id FROM problems"))
        return [p for p in problems if (p.source, p.source_id) not in known]
    def mark_problems(self, problems: list[Problem]):
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO problems VALUES (?, ?)",
                                [(p.source, p.source_id) for p in problems])

    # 回复
    def parse_answer(self, text: str) -> Answer:
        """不计入 / 分类 / 分类 关键词 / 每次 / 每次 分类"""
        text = text.strip()
        if text in ("不计入", "代付"):
            return Answer(exclude=True)
        if match := re.fullmatch(r"每次(?:都?询?问)?\s*(.*)", text, re.S):
            return Answer(every_time=True, category=self.find_category(match[1]) if match[1] else None)
        if not text:
            raise LedgerError("请写上分类。")
        first, *keyword = text.split(maxsplit=1)
        return Answer(category=self.find_category(first), keyword="".join(keyword))
    def answer(self, id: int, text: str) -> tuple[Expense, str]:
        """给一笔支出选分类。返回改完的支出，和对商户规则的说明。

        第一次遇到的商户会记住分类；已经归过类的只改这一笔。"""
        e, ans = self.get(id), self.parse_answer(text)
        rule = self.find_rule(e.merchant)
        first_time = e.status == "pending" and rule is None and bool(e.merchant)
        if (ans.keyword or ans.every_time) and not e.merchant:
            raise LedgerError("这一笔没有商户名，只能回复分类或“不计入”。")
        if ans.keyword and normalize(ans.keyword) not in normalize(e.merchant):
            raise LedgerError(f"「{ans.keyword}」不在商户名「{e.merchant}」里。")
        with self.db:
            if ans.exclude:
                self._set(id, "excluded", None)
            elif ans.category:
                self._set(id, "done", ans.category)
        note = ""
        if ans.every_time:
            self.set_rule(e.merchant, False, None)
            note = "以后这家每次都会询问。"
        elif ans.keyword:
            self.set_rule(ans.keyword, True, ans.category)
            note = f"以后名字里有「{ans.keyword}」的自动计入 {ans.category}。"
        elif ans.category and first_time:
            self.set_rule(e.merchant, False, ans.category)
            note = f"以后这家自动计入 {ans.category}。"
        elif ans.category and rule and rule.category and rule.category != ans.category:
            note = f"只改了这一笔，这家以后仍自动计入 {rule.category}。"
        return self.get(id), note

def parse_date(text: str) -> str | None:
    "从 2026/12/22 18:30、2026年12月22日 等写法里取出日期"
    if match := re.search(r"(\d{4})\D(\d{1,2})\D(\d{1,2})", text):
        try:
            return datetime.date(*map(int, match.groups())).isoformat()
        except ValueError:
            pass
    return None
