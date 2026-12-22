#!/usr/bin/env python3
"""
本地解析器：读取 Google Drive 同步下来的通知邮件 JSON → 解析 → 本地 SQLite

只用 Python 标准库，不登录任何服务。邮件原文由 Apps Script（card_mail_export.gs）导出到
  我的云端硬盘/card-tracker/inbox/<message_id>.json
并由 Google Drive 电脑版同步到本地。

用法：
  python card_mail_parse.py                  处理新文件一次（交给任务计划程序每分钟跑）
  python card_mail_parse.py --loop 30        常驻，每 30 秒检查一次（不用任务计划程序时）
  python card_mail_parse.py --reparse        改了解析规则后，重新解析全部邮件
  python card_mail_parse.py --show 20        打印最近 20 条
  python card_mail_parse.py --export-csv out.csv
  python card_mail_parse.py --inbox "G:\\My Drive\\card-tracker\\inbox"   手动指定目录
"""
import argparse
import html
import json
import logging
import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

# ───────────────────────── 配置 ─────────────────────────

# 和 chiharu3 的其他数据放在一起（data 不进 git）。机器人运行时按 CHIHARU_DATA 改到同一个数据目录
DATA_DIR = Path(__file__).resolve().parent.parent / "data" / "card-tracker"
DB_PATH = DATA_DIR / "transactions.db"
LOG_PATH = DATA_DIR / "card-tracker.log"

# 按发件人识别发卡行。subject 不匹配的邮件（营销等）记为 ignored。
# 某家格式特殊时，可以给它单独写 parse 函数：def parse_xxx(text) -> dict
# ⚠ 发件人是示例，以实际邮件为准。
ISSUERS = [
    {"name": "楽天カード",     "from": r"rakuten-card\.co\.jp", "subject": r"利用"},
    {"name": "三井住友カード", "from": r"vpass\.ne\.jp",        "subject": r"ご利用"},
    {"name": "JCB",            "from": r"jcb\.co\.jp",          "subject": r"ご利用"},
]

# ───────────────────────── 解析规则 ─────────────────────────

AMOUNT_RES = [
    re.compile(r"(?:ご?利用金額|お支払い?金額|金額)\s*[:：]?\s*[¥￥]?\s*([\d,]+)\s*円?"),
    re.compile(r"[¥￥]\s*([\d,]+)"),
    re.compile(r"([\d,]{2,})\s*円"),
]
DATE_RES = [
    re.compile(r"(?:ご?利用日時?|利用日)\s*[:：]?\s*(\d{4}[/年.-]\d{1,2}[/月.-]\d{1,2}日?(?:\s*\d{1,2}[:：]\d{2})?)"),
    re.compile(r"(\d{4}/\d{1,2}/\d{1,2}(?:\s+\d{1,2}:\d{2})?)"),
]
MERCHANT_RES = [
    re.compile(r"(?:ご?利用先(?:店名)?|ご?利用店名?|加盟店名?)\s*[:：]?\s*([^\n]+)"),
]


def first_match(text, regexes):
    for r in regexes:
        m = r.search(text)
        if m:
            return m.group(1)
    return None


def parse_generic(text: str) -> dict:
    amount_s = (first_match(text, AMOUNT_RES) or "").replace(",", "")
    merchant = first_match(text, MERCHANT_RES)
    return {
        "amount_jpy": int(amount_s) if amount_s else None,
        "used_at": first_match(text, DATE_RES) or "",
        "merchant": merchant.strip() if merchant else "",   # 有些卡的速报不含商户名
    }


def strip_html(s: str) -> str:
    s = re.sub(r"(?is)<(script|style).*?</\1>", "", s)
    s = re.sub(r"(?i)<br\s*/?>|</p>|</tr>|</div>", "\n", s)
    return html.unescape(re.sub(r"<[^>]+>", "", s))


def normalize(text: str) -> str:
    text = text.replace("\r", "")
    return re.sub(r"[ \t\u3000]+", " ", text)


def parse_mail(mail: dict) -> dict:
    sender, subject = mail.get("from", ""), mail.get("subject", "")
    issuer = next((i for i in ISSUERS if re.search(i["from"], sender)), None)
    base = {
        "msg_id": mail["id"],
        "received_at": to_local(mail.get("received_at", "")),
        "issuer": issuer["name"] if issuer else "",
        "subject": subject,
        "used_at": "", "amount_jpy": None, "merchant": "",
    }
    if issuer is None:
        return {**base, "status": "unknown_sender"}
    if issuer.get("subject") and not re.search(issuer["subject"], subject):
        return {**base, "status": "ignored"}
    text = normalize(mail.get("plain_body") or strip_html(mail.get("html_body", "")))
    p = (issuer.get("parse") or parse_generic)(text)
    return {**base, **p, "status": "ok" if p.get("amount_jpy") else "unparsed"}


def to_local(iso: str) -> str:
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return iso

# ───────────────────────── 文件 / 数据库 ─────────────────────────

def find_inbox() -> Path | None:
    """自动找 Google Drive 电脑版的同步目录"""
    if os.environ.get("CARD_INBOX"):
        return Path(os.environ["CARD_INBOX"])
    for letter in "GHIJKLMNOPQRSTUVWXYZDEF":
        for mydrive in ("My Drive", "マイドライブ", "我的云端硬盘"):
            p = Path(f"{letter}:/") / mydrive / "card-tracker" / "inbox"
            if p.is_dir():
                return p
    return None


SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
    msg_id      TEXT PRIMARY KEY,
    received_at TEXT,
    issuer      TEXT,
    used_at     TEXT,
    amount_jpy  INTEGER,
    merchant    TEXT,
    status      TEXT,      -- ok / unparsed / ignored / unknown_sender
    subject     TEXT,
    parsed_at   TEXT
);
"""
COLS = ["msg_id", "received_at", "issuer", "used_at", "amount_jpy", "merchant", "status", "subject"]


def open_db():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DB_PATH)
    db.executescript(SCHEMA)
    return db


def process(inbox: Path, reparse=False) -> int:
    db = open_db()
    done = set() if reparse else {r[0] for r in db.execute("SELECT msg_id FROM transactions")}
    n = 0
    for f in sorted(inbox.glob("*.json")):
        if f.stem in done:
            continue
        try:
            mail = json.loads(f.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError) as e:
            logging.warning("跳过 %s（可能还在同步）: %s", f.name, e)   # 下次再试
            continue
        r = parse_mail(mail)
        db.execute(
            f"INSERT OR REPLACE INTO transactions ({','.join(COLS)}, parsed_at) "
            f"VALUES ({','.join('?' * len(COLS))}, datetime('now','localtime'))",
            [r[c] for c in COLS],
        )
        n += 1
        if r["status"] == "ok":
            logging.info("%s ¥%s %s %s", r["issuer"], r["amount_jpy"], r["merchant"], r["used_at"])
        elif r["status"] == "unparsed":
            logging.warning("没解析出来: %s %s (%s)", r["issuer"], r["subject"], f.name)
    db.commit()
    db.close()
    return n


def show(limit: int):
    db = open_db()
    for row in db.execute("SELECT received_at, issuer, amount_jpy, merchant, used_at, status "
                          "FROM transactions WHERE status != 'ignored' "
                          "ORDER BY received_at DESC LIMIT ?", (limit,)):
        print(" | ".join("" if v is None else str(v) for v in row))


def export_csv(path: str):
    import csv
    db = open_db()
    cur = db.execute(f"SELECT {','.join(COLS[1:])} FROM transactions "
                     "WHERE status != 'ignored' ORDER BY received_at")
    with open(path, "w", newline="", encoding="utf-8-sig") as f:   # Excel 直接打开不乱码
        w = csv.writer(f)
        w.writerow([d[0] for d in cur.description])
        w.writerows(cur)
    print(f"已导出到 {path}")

# ───────────────────────── 入口 ─────────────────────────

def main():
    ap = argparse.ArgumentParser(description="解析 Drive 同步下来的信用卡通知邮件")
    ap.add_argument("--inbox", help="JSON 所在目录（默认自动查找 Google Drive）")
    ap.add_argument("--reparse", action="store_true", help="重新解析全部邮件")
    ap.add_argument("--loop", type=int, metavar="SEC", help="常驻运行，每 SEC 秒检查一次")
    ap.add_argument("--show", type=int, metavar="N", help="打印最近 N 条")
    ap.add_argument("--export-csv", metavar="PATH")
    args = ap.parse_args()

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=LOG_PATH, level=logging.INFO, encoding="utf-8",
                        format="%(asctime)s %(levelname)s %(message)s")

    if args.show:
        return show(args.show)
    if args.export_csv:
        return export_csv(args.export_csv)

    inbox = Path(args.inbox) if args.inbox else find_inbox()
    if not inbox or not inbox.is_dir():
        raise SystemExit("找不到 inbox 目录：用 --inbox 指定，或设置环境变量 CARD_INBOX")

    if args.loop:
        while True:
            try:
                process(inbox)
            except Exception:
                logging.exception("处理失败")
            time.sleep(args.loop)
    else:
        n = process(inbox, reparse=args.reparse)
        if args.reparse:
            print(f"重新解析了 {n} 封")


if __name__ == "__main__":
    main()
