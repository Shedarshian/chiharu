/**
 * Gmail 通知邮件原文导出器：带指定标签的每封邮件 → Drive 里的一个 JSON 文件
 * 不做任何解析，解析交给本地脚本（card_mail_parse.py）。
 *
 * 前置：在 Gmail 建一个过滤器，例如
 *   来自: rakuten-card.co.jp OR vpass.ne.jp OR qa.jcb.co.jp
 *   操作: 应用标签「card-notify」，并勾选「不要将其发送到垃圾邮件」
 * 以后加卡/换卡只改这个过滤器，本脚本不用动。
 *
 * 部署：
 *   1. script.google.com → 新建项目 → 粘贴本文件
 *   2. 运行 setup()：授权并创建每分钟触发器
 *   3. （可选）运行 backfill() 导出过去一年的历史邮件
 *   4. 电脑上装 Google Drive 电脑版；文件出现在 我的云端硬盘/card-tracker/inbox/
 *
 * JSON 字段：id, thread_id, received_at (ISO 8601), from, to, subject,
 *            plain_body, html_body（只在没有纯文本正文时才填）
 */

const CONFIG = {
  LABEL: 'card-notify',          // Gmail 过滤器打的标签
  FOLDER_PATH: ['card-tracker', 'inbox'],
  LOOKBACK: '3d',
  MAX_SEEN_IDS: 400,
};

function exportNewMails() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(5000)) return;
  try {
    const seen = loadSeen_();
    const folder = getFolder_();
    const q = `label:${CONFIG.LABEL} newer_than:${CONFIG.LOOKBACK}`;
    for (const th of GmailApp.search(q, 0, 100)) {
      for (const msg of th.getMessages()) {
        if (seen.has(msg.getId())) continue;
        writeJson_(folder, msg, false);
        seen.add(msg.getId());
      }
    }
    saveSeen_(seen);
  } finally {
    lock.releaseLock();
  }
}

/** 一次性：导出过去一段时间的邮件（按文件名判断是否已存在，可重复运行） */
function backfill() {
  const folder = getFolder_();
  const q = `label:${CONFIG.LABEL} newer_than:365d`;
  let start = 0, n = 0;
  while (true) {
    const threads = GmailApp.search(q, start, 100);
    if (!threads.length) break;
    for (const th of threads) for (const msg of th.getMessages()) {
      if (writeJson_(folder, msg, true)) n++;
    }
    start += threads.length;
  }
  Logger.log(`backfill 新导出 ${n} 封`);
}

function writeJson_(folder, msg, checkExists) {
  const name = `${msg.getId()}.json`;
  if (checkExists && folder.getFilesByName(name).hasNext()) return false;
  const plain = msg.getPlainBody();
  const data = {
    id: msg.getId(),
    thread_id: msg.getThread().getId(),
    received_at: msg.getDate().toISOString(),
    from: msg.getFrom(),
    to: msg.getTo(),
    subject: msg.getSubject(),
    plain_body: plain,
    html_body: plain ? '' : msg.getBody(),
  };
  folder.createFile(name, JSON.stringify(data, null, 1), 'application/json');
  return true;
}

function getFolder_() {
  let f = DriveApp.getRootFolder();
  for (const name of CONFIG.FOLDER_PATH) {
    const it = f.getFoldersByName(name);
    f = it.hasNext() ? it.next() : f.createFolder(name);
  }
  return f;
}

function loadSeen_() {
  const s = PropertiesService.getScriptProperties().getProperty('SEEN_IDS');
  return new Set(s ? JSON.parse(s) : []);
}

function saveSeen_(seen) {
  const ids = Array.from(seen).slice(-CONFIG.MAX_SEEN_IDS);
  PropertiesService.getScriptProperties().setProperty('SEEN_IDS', JSON.stringify(ids));
}

/** 运行一次：授权并创建每分钟触发器（重复运行不会重复创建） */
function setup() {
  ScriptApp.getProjectTriggers()
    .filter(t => t.getHandlerFunction() === 'exportNewMails')
    .forEach(t => ScriptApp.deleteTrigger(t));
  ScriptApp.newTrigger('exportNewMails').timeBased().everyMinutes(1).create();
  exportNewMails();
}
