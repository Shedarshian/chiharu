"""支出记账。只在 .env 里 EXPENSE_GROUP 指定的 QQ 群里、由 SUPERUSERS 使用。

自动读取默认关闭，用 -expense.on 开启。开启后各个来源每分钟读一次，新的支出按商户归类后在群里通知，没有规则的先在群里询问，引用那条消息回复分类即可。
要加新的来源：写一个返回 (支出, 没能处理的内容) 的函数，加进 SOURCES。
"""
import asyncio, datetime, re
from collections import defaultdict
from pathlib import Path
from typing import Callable
from nonebot import get_driver, on_message, require
from nonebot.adapters import Bot, Event
from nonebot.adapters.onebot.v11 import GroupMessageEvent, MessageEvent
from nonebot.log import logger
from nonebot.matcher import Matcher
from nonebot.params import Depends
from card_tracker import card_mail_parse
from .helper.helper import Group, QQGroup, QQUser, User, getGroup, getUser, rel
from .helper.ledger import Expense, Ledger, LedgerError, Payment, Problem, normalize, parse_date
from .helper.platform import find_bot, is_superuser, not_command, qq_command, send_to
from .tools import get_text

require("nonebot_plugin_apscheduler")

from nonebot_plugin_apscheduler import scheduler

INTERVAL = 60
# 早于这个天数的算历史记录（比如第一次导入过去一年的邮件），合并通知，询问也分批，免得刷屏
RECENT_DAYS = 3
OLD_NOTICES = 5
OLD_QUESTIONS = 5
LIST_LENGTH = 40

config = get_driver().config
def _get_group() -> QQGroup | None:
    if not (value := str(getattr(config, "expense_group", None) or "").strip()):
        return None
    if not value.isdecimal():
        logger.warning("记账：.env 里的 EXPENSE_GROUP 要写群号，这次不启用。")
        return None
    return QQGroup(int(value))
GROUP = _get_group()
ledger = Ledger(rel("expense.db"))

# 来源

def card_mail() -> tuple[list[Payment], list[Problem]]:
    """信用卡通知邮件，由 card_tracker 解析。"""
    card_mail_parse.DATA_DIR = Path(rel("card-tracker/"))
    card_mail_parse.DB_PATH = card_mail_parse.DATA_DIR / "transactions.db"
    inbox = getattr(config, "expense_inbox", None) or card_mail_parse.find_inbox()
    if not inbox or not Path(inbox).is_dir():
        raise FileNotFoundError("找不到 Google Drive 同步下来的 card-tracker/inbox 文件夹，"
                                "可以在 .env 里用 EXPENSE_INBOX 指定")
    card_mail_parse.process(Path(inbox))
    payments, problems = [], []
    db = card_mail_parse.open_db()
    try:
        rows = db.execute("SELECT msg_id, received_at, issuer, used_at, amount_jpy, merchant, status, subject"
                          " FROM transactions WHERE status != 'ignored' ORDER BY received_at").fetchall()
    finally:
        db.close()
    for msg_id, received_at, issuer, used_at, amount, merchant, status, subject in rows:
        if status == "ok":
            date = parse_date(used_at) or parse_date(received_at) or datetime.date.today().isoformat()
            payments.append(Payment("card_mail", msg_id, date, amount, merchant, issuer))
        else:
            reason = "没有解析出金额" if status == "unparsed" else "发件人不在 ISSUERS 里"
            problems.append(Problem("card_mail", msg_id, f"{issuer or '未知来源'}「{subject}」：{reason}"))
    return payments, problems

SOURCES: list[Callable[[], tuple[list[Payment], list[Problem]]]] = [card_mail]

# 消息

QUOTED = re.compile(r"【记账#(\d+)】") # 引用回复靠它找到是哪一笔

def yen(amount: int) -> str:
    return f"{'-' * (amount < 0)}¥{abs(amount):,}"
def total(expenses: list[Expense]) -> int:
    return sum(e.amount for e in expenses)
def in_category(e: Expense, name: str) -> bool:
    return e.category is not None and (e.category == name or e.category.startswith(name + "/"))
def category_list() -> str:
    return "，".join(f"{id} {name}" for id, name in ledger.categories().items())

def title(e: Expense) -> str:
    where = " · ".join(filter(None, [e.date, e.account]))
    return f"【记账#{e.id}】{yen(e.amount)} {e.merchant or '（没有商户名）'}\n{where}"
def duplicate_note(e: Expense) -> str:
    same = ledger.duplicates(e)
    return f"\n⚠ 和 #{same[-1].id} 同一天、金额相同，如果是重复的请回复“不计入”。" if same else ""
def state(e: Expense) -> str:
    if e.status == "excluded":
        return "不计入支出"
    if e.status == "pending" or not e.category:
        return "还没有分类，请回复分类"
    month = ledger.select("status = 'done' AND date LIKE ?", e.date[:7] + "%")
    return f"已计入 {e.category}（{int(e.date[5:7])}月合计 {yen(total([o for o in month if in_category(o, e.category)]))}）"
def notice(e: Expense) -> str:
    return f"{title(e)}\n{state(e)}{duplicate_note(e)}\n要修改请回复本条：分类，或“不计入”。"
def question(e: Expense) -> str:
    text = f"{title(e)}{duplicate_note(e)}\n"
    if not e.merchant:
        text += "计入哪个分类？请回复本条消息。"
    elif ledger.find_rule(e.merchant): # 有规则还来问，就是每次都询问的
        text += "这家每次都询问，这次计入哪个分类？请回复本条消息。"
    else:
        text += "第一次遇到这家，计入哪个分类？请回复本条消息。"
    text += f"\n{category_list()}\n· 分类的编号或名字"
    if e.merchant and not ledger.find_rule(e.merchant):
        text += ("：以后这家都自动计入\n· 分类 关键词：以后名字里有这个词的都自动计入，适合连锁店"
                 "\n· 每次 分类：只计这一笔，以后每次都询问")
    return text + "\n· 不计入：代付等，这一笔不算支出"
def summary(expenses: list[Expense]) -> str:
    by: dict[str, list[Expense]] = defaultdict(list)
    for e in expenses:
        by[e.category or ""].append(e)
    return "\n".join([f"【记账】补记了 {len(expenses)} 笔以前的支出，共 {yen(total(expenses))}"]
                     + [f"{name} {yen(total(es))}（{len(es)}笔）" for name, es in by.items()])

def next_question(oldest_recent: str) -> Expense | None:
    asked = ledger.select("status = 'pending' AND notified = 1")
    names = {normalize(e.merchant) for e in asked if not ledger.find_rule(e.merchant)} - {""}
    old = sum(e.date < oldest_recent for e in asked)
    for e in ledger.select("status = 'pending' AND notified = 0"):
        # 历史记录里同一家只问一次，回答后其余的一起归类
        if e.date >= oldest_recent or old < OLD_QUESTIONS and normalize(e.merchant) not in names:
            return e
    return None

sending = asyncio.Lock()
async def flush(bot: Bot):
    """发送还没有通知的支出和询问。发送失败的留到下次。"""
    assert GROUP is not None
    async with sending:
        recent = (datetime.date.today() - datetime.timedelta(days=RECENT_DAYS)).isoformat()
        try:
            old = ledger.select("status = 'done' AND notified = 0 AND date < ?", recent)
            if len(old) > OLD_NOTICES:
                await send_to(bot, GROUP, summary(old))
                ledger.mark_notified(*(e.id for e in old))
            while found := ledger.select("status = 'done' AND notified = 0"):
                await send_to(bot, GROUP, notice(found[0]))
                ledger.mark_notified(found[0].id)
                await asyncio.sleep(1)
            while e := next_question(recent):
                await send_to(bot, GROUP, question(e))
                ledger.mark_notified(e.id)
                await asyncio.sleep(1)
        except Exception as e:
            logger.warning(f"记账：群消息发送失败，稍后重试：{e!r}")

last_error: dict[str, str] = {}
collecting = asyncio.Lock()
async def collect(bot: Bot):
    """读取各个来源。读取失败的原因留在 last_error 里。"""
    async with collecting:
        await _collect(bot)
async def _collect(bot: Bot):
    assert GROUP is not None
    for source in SOURCES:
        try:
            payments, problems = await asyncio.to_thread(source)
        except Exception as e:
            if last_error.get(source.__name__) != (str(e) or repr(e)): # 同样的错误只记一次日志
                logger.warning(f"记账：读取 {source.__name__} 失败：{e!r}")
            last_error[source.__name__] = str(e) or repr(e)
            continue
        last_error.pop(source.__name__, None)
        for payment in payments:
            ledger.add(payment)
        if problems := ledger.new_problems(problems):
            lines = [p.text for p in problems[:5]] + ["……"] * (len(problems) > 5)
            try:
                await send_to(bot, GROUP, f"【记账】有 {len(problems)} 封通知没能记账，需要时请用 -expense.add 手动计入：\n"
                              + "\n".join(lines))
                ledger.mark_problems(problems)
            except Exception as e:
                logger.warning(f"记账：群消息发送失败，稍后重试：{e!r}")

if GROUP is None:
    logger.info("记账：.env 里没有设置 EXPENSE_GROUP，不启用。")
else:
    @scheduler.scheduled_job("interval", seconds=INTERVAL, id="expense", max_instances=1, coalesce=True)
    async def poll():
        # QQ 没有连上时先不读，免得漏掉通知
        if ledger.auto and (bot := find_bot(GROUP)) is not None:
            await collect(bot)
            await flush(bot)

# 引用回复

async def quoted_id(event: Event, plain: bool = Depends(not_command)) -> int | None:
    if not plain or not isinstance(event, GroupMessageEvent) or QQGroup(event.group_id) != GROUP:
        return None
    if not event.reply or event.reply.sender.user_id != event.self_id \
            or not is_superuser(QQUser(event.user_id, "")):
        return None
    match = QUOTED.match(event.reply.message.extract_plain_text())
    return int(match[1]) if match else None
async def is_answer(id: int | None = Depends(quoted_id)) -> bool:
    return id is not None

async def reply_answer(matcher: Matcher, bot: Bot, id: int, text: str):
    try:
        e, note = ledger.answer(id, text)
    except LedgerError as error:
        # 带上编号，引用这条错误提示重新回答也可以
        await matcher.finish(f"【记账#{id}】{error}\n可用的分类：{category_list()}\n添加分类：-expense.category.add 名称")
    await matcher.send(f"{title(e)}\n{state(e)}" + (f"\n{note}" if note else ""))
    await flush(bot)

# 先于对局处理，免得回复的编号被当成走子
answer = on_message(rule=is_answer, priority=0, block=True)
@answer.handle()
async def answer_handle(event: GroupMessageEvent, bot: Bot, matcher: Matcher, id: int = Depends(quoted_id)):
    await reply_answer(matcher, bot, id, event.get_plaintext())

# 指令

async def allowed(matcher: Matcher, group: Group = Depends(getGroup), user: User = Depends(getUser)):
    if not is_superuser(user):
        matcher.skip()
    if GROUP is None:
        await matcher.finish("还没有设置记账群，请在 chiharu3/.env 里写上 EXPENSE_GROUP=群号，然后重启机器人。"
                             + (f"\n本群群号是 {group.group_id}。" if isinstance(group, QQGroup) else ""))
    if group != GROUP:
        await matcher.finish("记账功能只能在记账群里使用。")
def command(name: str):
    return qq_command(name, hide=True)
async def month_arg(matcher: Matcher, text: str = Depends(get_text)) -> str:
    if not text:
        return datetime.date.today().isoformat()[:7]
    if not (match := re.fullmatch(r"(\d{4})[-/.年](\d{1,2})月?", text)) or not 1 <= int(match[2]) <= 12:
        await matcher.finish("月份请写成 2026-12 这样。")
    return f"{match[1]}-{int(match[2]):02}"

HELP = """支出记账，只能在本群由管理员使用。
引用机器人的记账消息回复，可以选择或修改分类：
  分类：编号或名字，如 1、饮食、live
  分类 关键词：以后名字里有这个词的都自动计入
  每次 分类：这家以后每次都询问
  不计入：代付等，不算支出
-expense.on、-expense.off：开启、关闭自动读取
-expense.add 金额 分类 [说明]：手动计入一笔
-expense.set 编号 分类：同引用回复，用 # 后面的编号指定哪一笔
-expense.pending：还没有分类的支出
-expense.report [2026-12]：一个月的分类合计
-expense.list [2026-12]：一个月的明细
-expense.category：查看分类
-expense.category.add 名称：增加分类，下级分类写成 推活/谷子
-expense.merchant：查看商户规则
-expense.merchant.set 分类 商户名或关键词：修改规则，分类写“每次”则每次询问，写“清除”则删除规则"""

help_ = command("expense")
@help_.handle(parameterless=[Depends(allowed)])
async def help_handle():
    await help_.send(f"{HELP}\n自动读取现在是{'开启' if ledger.auto else '关闭'}的。")

on = command("expense.on")
@on.handle(parameterless=[Depends(allowed)])
async def on_handle(bot: Bot):
    ledger.auto = True
    await on.send(f"已开启自动读取，每 {INTERVAL} 秒读一次。关闭：-expense.off")
    # 马上读一次，有问题可以立刻看到
    await collect(bot)
    if last_error:
        await on.send("这次没有读取成功，之后会继续重试：\n" + "\n".join(last_error.values()))
    await flush(bot)

off = command("expense.off")
@off.handle(parameterless=[Depends(allowed)])
async def off_handle():
    ledger.auto = False
    await off.send("已关闭自动读取。手动计入和回复分类仍然可用，关闭期间的邮件会在重新开启后补记。开启：-expense.on")

add = command("expense.add")
@add.handle(parameterless=[Depends(allowed)])
async def add_handle(event: MessageEvent, text: str = Depends(get_text)):
    amount, name, *note = [*text.split(maxsplit=2), "", ""][:3]
    if not (match := re.fullmatch(r"(-?)[¥￥]?(\d[\d,]*)[円元]?", amount)) or not name:
        await add.finish("格式：-expense.add 金额 分类 [说明]\n例：-expense.add 1200 饮食 午饭\n金额以日元计，退款写负数。")
    if not (number := int(match[1] + match[2].replace(",", ""))):
        await add.finish("金额不能是 0。")
    try:
        category = ledger.find_category(name)
    except LedgerError as error:
        await add.finish(f"{error}\n可用的分类：{category_list()}")
    e = ledger.add_done(Payment("manual", str(event.message_id), datetime.date.today().isoformat(),
                                number, "".join(note).strip() or "手动计入", ""), category)
    if e is not None:
        await add.send(notice(e))

set_ = command("expense.set")
@set_.handle(parameterless=[Depends(allowed)])
async def set_handle(bot: Bot, matcher: Matcher, text: str = Depends(get_text)):
    if not (match := re.fullmatch(r"#?(\d+)\s+(.+)", text, re.S)):
        await set_.finish("格式：-expense.set 编号 分类\n例：-expense.set 12 饮食")
    await reply_answer(matcher, bot, int(match[1]), match[2])

def lines(expenses: list[Expense]) -> list[str]:
    ret = [f"#{e.id} {e.date[5:]} {yen(e.amount)} {e.merchant or '（没有商户名）'}"
           + {"done": f"：{e.category}", "excluded": "：不计入", "pending": "：待分类"}[e.status]
           for e in expenses[-LIST_LENGTH:]]
    if len(expenses) > LIST_LENGTH:
        ret.insert(0, f"（只显示最后 {LIST_LENGTH} 笔，共 {len(expenses)} 笔）")
    return ret

pending = command("expense.pending")
@pending.handle(parameterless=[Depends(allowed)])
async def pending_handle():
    if not (expenses := ledger.select("status = 'pending'")):
        await pending.finish("没有待分类的支出。")
    await pending.send("\n".join(["待分类的支出，用 -expense.set 编号 分类 归类："] + lines(expenses)))

list_ = command("expense.list")
@list_.handle(parameterless=[Depends(allowed)])
async def list_handle(month: str = Depends(month_arg)):
    expenses = ledger.select("date LIKE ?", month + "%")
    await list_.send("\n".join([f"{month} 支出明细"] + lines(expenses)) if expenses else f"{month} 没有支出。")

report = command("expense.report")
@report.handle(parameterless=[Depends(allowed)])
async def report_handle(month: str = Depends(month_arg)):
    expenses = ledger.select("date LIKE ?", month + "%")
    done = [e for e in expenses if e.status == "done"]
    ret = [f"{month} 支出合计 {yen(total(done))}（{len(done)}笔）"]
    names = list(ledger.categories().values())
    for parent in [n for n in names if "/" not in n]:
        for name in [parent] + [n for n in names if n.startswith(parent + "/")]:
            if es := [e for e in done if in_category(e, name)]:
                ret.append(f"{'  ' * (name != parent)}{name.rpartition('/')[2]} {yen(total(es))}（{len(es)}笔）")
    for status, name in (("pending", "待分类"), ("excluded", "不计入")):
        if es := [e for e in expenses if e.status == status]:
            ret.append(f"另有{name} {yen(total(es))}（{len(es)}笔）")
    await report.send("\n".join(ret))

category = command("expense.category")
@category.handle(parameterless=[Depends(allowed)])
async def category_handle():
    await category.send("\n".join(["支出分类："] + [f"{id} {name}" for id, name in ledger.categories().items()]
                                  + ["增加分类：-expense.category.add 名称"]))

category_add = command("expense.category.add")
@category_add.handle(parameterless=[Depends(allowed)])
async def category_add_handle(text: str = Depends(get_text)):
    if not text:
        await category_add.finish("格式：-expense.category.add 名称\n例：-expense.category.add 交通，下级分类写成 推活/谷子")
    try:
        id = ledger.add_category(text)
    except LedgerError as error:
        await category_add.finish(str(error))
    await category_add.send(f"已增加分类：{id} {ledger.categories()[id]}")

merchant = command("expense.merchant")
@merchant.handle(parameterless=[Depends(allowed)])
async def merchant_handle():
    ret = [f"{'含 ' * r.is_keyword}{r.merchant}：{r.category or '每次询问'}" for r in ledger.rules()]
    await merchant.send("\n".join(ret) if ret else "还没有商户规则。回答询问后会自动记住。")

merchant_set = command("expense.merchant.set")
@merchant_set.handle(parameterless=[Depends(allowed)])
async def merchant_set_handle(bot: Bot, text: str = Depends(get_text)):
    name, *keyword = text.split(maxsplit=1)[:2] or [""]
    if not keyword:
        await merchant_set.finish("格式：-expense.merchant.set 分类 商户名或关键词\n例：-expense.merchant.set 饮食 セブン")
    if name == "清除":
        await merchant_set.finish("已删除这条规则。" if ledger.remove_rule(keyword[0]) else "没有这条规则。")
    try:
        target = None if name in ("每次", "每次询问") else ledger.find_category(name)
    except LedgerError as error:
        await merchant_set.finish(f"{error}\n可用的分类：{category_list()}")
    ledger.set_rule(keyword[0], True, target)
    await merchant_set.send(f"以后名字里有「{keyword[0]}」的" + (f"自动计入 {target}。已经记过的不变。" if target else "每次都会询问。"))
    await flush(bot)
