# card-tracker

信用卡「ご利用通知」邮件 → 本地 SQLite 的自动记账。云端只搬运邮件原文，解析全部在本地。

```
Gmail 过滤器（打标签 card-notify）
  → card_mail_export.gs（Apps Script，每分钟）：每封邮件存成 Drive/card-tracker/inbox/<msg_id>.json
  → Google Drive 电脑版同步到本地
  → card_mail_parse.py（本地）：解析 → chiharu3\data\card-tracker\transactions.db
```

在记账群里用 `-expense.on` 开启后，chiharu3 每分钟自动执行一次解析，并把结果记进支出账本（`plugins/expense.py`），不需要再设任务计划程序或 `--loop`。

## 文件

| 文件 | 运行位置 | 作用 |
|---|---|---|
| `card_mail_export.gs` | Google Apps Script | 导出带 `card-notify` 标签的邮件原文为 JSON（id, received_at, from, to, subject, plain_body, html_body）。不做解析。`setup()` 建每分钟触发器，`backfill()` 导出过去一年。 |
| `card_mail_parse.py` | 本地 Windows（Python 3.10+，仅标准库） | 读 inbox 里的 JSON，按发件人识别发卡行、解析金额/日期/商户，写入 SQLite；按 msg_id 去重。 |

## 初始化

1. Gmail 过滤器：来自 `<各发卡行发件地址>` → 应用标签 `card-notify`，不要发送到垃圾邮件
2. Apps Script：粘贴 `card_mail_export.gs` → 运行 `setup()`（可选 `backfill()`）
3. 本地安装 Google Drive 电脑版；串流模式下把 `card-tracker` 文件夹设为可离线使用
4. 本地按实际邮件修改 `card_mail_parse.py` 里的 `ISSUERS`

## card_mail_parse.py 用法

```
python card_mail_parse.py                 # 处理新文件一次
pythonw card_mail_parse.py --loop 30      # 常驻，每 30 秒检查
python card_mail_parse.py --reparse       # 改解析规则后重新解析全部
python card_mail_parse.py --show 20       # 最近 20 条
python card_mail_parse.py --export-csv out.csv
python card_mail_parse.py --inbox "G:\My Drive\card-tracker\inbox"   # 手动指定目录（或设环境变量 CARD_INBOX）
```

不开机器人、只用解析器时，每分钟定时运行（任务计划程序）：

```
schtasks /Create /TN "CardMailParse" /SC MINUTE /MO 1 /F /TR "\"<pythonw.exe 路径>\" \"<项目路径>\card_mail_parse.py\""
```

## 数据

`transactions` 表：`msg_id, received_at, issuer, used_at, amount_jpy, merchant, status, subject, parsed_at`

`status`：`ok` 解析成功 / `unparsed` 没解析出金额（看日志调规则）/ `ignored` 标题不匹配（营销邮件等）/ `unknown_sender` 发件人不在 `ISSUERS` 里

日志：`chiharu3\data\card-tracker\card-tracker.log`

## 已知限制

- 发件地址和解析正则是通用写法，需要按各家真实邮件调整
- 部分卡的速报不含商户名；网购、海外服务、自动扣款类的通知可能在明细确定时才到
- PayPay卡：绑定到 PayPay App 后速报只走 App 推送，不发邮件（待定）
