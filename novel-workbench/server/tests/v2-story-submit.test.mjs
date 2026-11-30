import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import test from "node:test";
import { openDatabase } from "../db.mjs";
import { readStoryDoc, saveStoryDoc, storyIndex, StoryConflictError } from "../story.mjs";
import { packageSubmission, preflightSubmission } from "../submissions.mjs";

function sha256Of(text) {
  return createHash("sha256").update(text, "utf8").digest("hex");
}

function makeBook(root, { words = 20000, chapters = 10, targetWords = 20000 } = {}) {
  const book = join(root, "book");
  for (const dir of ["正文", "大纲", "设定", "追踪", "投稿包", "_pipeline"]) {
    mkdirSync(join(book, dir), { recursive: true });
  }
  writeFileSync(join(book, "设定", "角色.md"), "## 陈砚\n- 身份：厂办会计\n", "utf8");
  writeFileSync(join(book, "大纲", "卷纲_第一卷.md"), "- 主线：顶职名额\n", "utf8");
  writeFileSync(join(book, "大纲", "目录_前12章.md"), "1. 换名\n", "utf8");
  const chapterBodies = [];
  writeFileSync(join(book, "投稿包", "体检报告.md"), "# 体检\n", "utf8");
  writeFileSync(join(book, "投稿包", "投稿邮件.md"), "# 邮件\n", "utf8");

  const records = {};
  const baseWords = Math.floor(words / chapters);
  const extraWords = words % chapters;
  for (let number = 1; number <= chapters; number += 1) {
    const title = number === 1 ? "测试" : `测试${number}`;
    const filePath = `正文/第${String(number).padStart(3, "0")}章_${title}.md`;
    const chapterWords = baseWords + (number <= extraWords ? 1 : 0);
    const heading = `# 第${String(number).padStart(3, "0")}章 ${title}\n\n`;
    const body = `${heading}${"文".repeat(chapterWords - heading.replace(/\s+/g, "").length)}\n`;
    chapterBodies.push(body);
    writeFileSync(join(book, filePath), body, "utf8");
    records[String(number)] = {
      actual: baseWords + (number <= extraWords ? 1 : 0),
      body_sha256: sha256Of(body),
    };
  }
  writeFileSync(join(book, "投稿包", "全文.md"), `${chapterBodies.map((body) => body.trim()).join("\n\n")}\n`, "utf8");
  writeFileSync(join(book, "追踪", "_tracking-state.json"), JSON.stringify({
    last_committed_chapter: chapters,
    wordcount_records: records,
  }), "utf8");
  writeFileSync(join(book, "_pipeline", "state.json"), JSON.stringify({
    chapters_committed: chapters,
    words_total: words,
    target_words: targetWords,
  }), "utf8");
  return book;
}

function insertBookRows(db, bookPath, title = "测试书") {
  const state = JSON.parse(readFileSync(join(bookPath, "_pipeline", "state.json"), "utf8"));
  const tracking = JSON.parse(readFileSync(join(bookPath, "追踪", "_tracking-state.json"), "utf8"));
  const info = db.prepare(`
    INSERT INTO books (path, synced_at, title, chapters_committed, words_total, target_words)
    VALUES (?, ?, ?, ?, ?, ?)
  `).run(
    bookPath, new Date().toISOString(), title, state.chapters_committed,
    state.words_total, state.target_words,
  );
  const bookId = Number(info.lastInsertRowid);
  for (let number = 1; number <= state.chapters_committed; number += 1) {
    const chapter = tracking.wordcount_records[String(number)];
    const title = number === 1 ? "测试" : `测试${number}`;
    db.prepare(`
      INSERT INTO chapters (book_id, number, title, file_path, words, committed, sha256, dirty)
      VALUES (?, ?, ?, ?, ?, 1, ?, 0)
    `).run(
      bookId, number, title,
      `正文/第${String(number).padStart(3, "0")}章_${title}.md`,
      chapter.actual,
      chapter.body_sha256,
    );
  }
  return db.prepare("SELECT * FROM books WHERE id = ?").get(bookId);
}

test("故事库索引与文件保存", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-story-"));
  const book = makeBook(root);
  try {
    const index = storyIndex(book);
    assert.equal(index.groups.find((group) => group.id === "characters").docs[0].exists, true);
    const doc = readStoryDoc(book, "设定/角色.md");
    const saved = saveStoryDoc({
      bookPath: book, relPath: "设定/角色.md",
      content: `${doc.content}\n## 陈磊\n- 身份：弟弟\n`,
      baseSha: doc.sha256,
    });
    assert.ok(saved.words > doc.words);
    assert.throws(() => saveStoryDoc({
      bookPath: book, relPath: "设定/角色.md", content: "x", baseSha: "bad",
    }), StoryConflictError);
  } finally {
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("故事库大纲组按卷动态（多卷书的第二卷也可见）", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-story-vols-"));
  const book = join(root, "book");
  for (const dir of ["正文", "大纲", "设定", "追踪"]) mkdirSync(join(book, dir), { recursive: true });
  writeFileSync(join(book, "大纲", "卷纲_第一卷.md"), "- 主线：顶职\n", "utf8");
  writeFileSync(join(book, "大纲", "卷纲_第二卷.md"), "- 主线：南下\n", "utf8");
  writeFileSync(join(book, "大纲", "目录_第1卷.md"), "1. 换名\n", "utf8");
  writeFileSync(join(book, "大纲", "目录_第2卷.md"), "1. 南下\n", "utf8");
  writeFileSync(join(book, "大纲", "细纲_第001章.md"), "- 换名\n", "utf8");
  try {
    const index = storyIndex(book);
    const outline = index.groups.find((group) => group.id === "outline");
    const paths = outline.docs.map((doc) => doc.path);
    // 两卷卷纲与两卷目录都要出现在大纲组里（写死单卷时只会有一卷）
    assert.ok(paths.includes("大纲/卷纲_第一卷.md"), JSON.stringify(paths));
    assert.ok(paths.includes("大纲/卷纲_第二卷.md"), JSON.stringify(paths));
    assert.ok(paths.includes("大纲/目录_第1卷.md"), JSON.stringify(paths));
    assert.ok(paths.includes("大纲/目录_第2卷.md"), JSON.stringify(paths));
    // 第一卷排在第二卷之前（按卷号自然序，不是字典序 第1/第10/第2）
    assert.ok(paths.indexOf("大纲/卷纲_第一卷.md") < paths.indexOf("大纲/卷纲_第二卷.md"), JSON.stringify(paths));
    // 细纲仍走 chapter_outlines，不混进大纲组
    assert.ok(!paths.some((p) => p.includes("细纲_")), JSON.stringify(paths));
    assert.equal(index.chapter_outlines.length, 1);
  } finally {
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("投稿预检与不可变投稿包", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-"));
  const bookPath = makeBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    const book = insertBookRows(db, bookPath);
    const ready = preflightSubmission(db, book);
    assert.equal(ready.ready, true, JSON.stringify(ready.checks));

    const packaged = packageSubmission(db, book, { channel: "七猫", confirmations: [true, true, true, true] });
    assert.ok(existsSync(join(bookPath, packaged.path, "MANIFEST.json")));
    const manifest = JSON.parse(readFileSync(join(bookPath, packaged.path, "MANIFEST.json"), "utf8"));
    assert.equal(manifest.channel, "七猫");
    assert.ok(manifest.files.some((file) => file.name === "全文.md"));

    db.prepare("UPDATE chapters SET dirty = 1 WHERE book_id = 1").run();
    const blocked = preflightSubmission(db, db.prepare("SELECT * FROM books WHERE id = 1").get());
    assert.equal(blocked.ready, false);
    assert.ok(blocked.checks.some((check) => check.id === "dirty" && !check.ok));
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

// ── 0.9 preflight 参数化：去掉「永久失败」的写死值 ──────────────────────
function makeMultiVolBook(root) {
  // 新书流水线的真实产物命名：卷纲_第N卷.md / 目录_第N卷.md（没有 目录_前12章.md）
  const book = makeBook(root, { words: 610000, chapters: 60, targetWords: 600000 });
  writeFileSync(join(book, "大纲", "卷纲_第二卷.md"), "- 主线：南下\n", "utf8");
  writeFileSync(join(book, "大纲", "目录_第1卷.md"), "1. 换名\n", "utf8");
  return book;
}

test("0.9 多卷书按实际大纲文件判定（不再写死 卷纲_第一卷+目录_前12章）", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-multi-"));
  const bookPath = makeMultiVolBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    const book = insertBookRows(db, bookPath, "多卷书");
    const ready = preflightSubmission(db, book);
    assert.equal(ready.ready, true, JSON.stringify(ready.checks));
    // 投稿包应把扫到的所有大纲一起打包（确认 gate 全勾）
    const packaged = packageSubmission(db, book, { channel: "七猫", confirmations: [true, true, true, true] });
    const manifest = JSON.parse(readFileSync(join(bookPath, packaged.path, "MANIFEST.json"), "utf8"));
    const names = manifest.files.map((f) => f.name);
    assert.ok(names.includes("卷纲_第一卷.md") && names.includes("卷纲_第二卷.md"), JSON.stringify(names));
    assert.ok(names.includes("目录_第1卷.md"), JSON.stringify(names));
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("0.9 字数门槛用 target_words（25 万字书不再被 2 万卡死/放行错线）", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-target-"));
  const bookPath = makeBook(root, { words: 50000, chapters: 25, targetWords: 600000 });
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    // 60 万字目标的书只写了 5 万字：按旧写死的 2 万会「可投」，按 target 应不可投
    let book = insertBookRows(db, bookPath, "长篇");
    let result = preflightSubmission(db, book);
    const wordsCheck = result.checks.find((c) => c.id === "words");
    assert.equal(wordsCheck.ok, false, JSON.stringify(wordsCheck));
    assert.match(wordsCheck.label, /600,000/);
    assert.ok(wordsCheck.fix, "每个检查项应带 fix 修复指引");

    // target_words 为 null（老书/未同步）回退 20000，保持旧行为
    db.prepare("UPDATE books SET target_words = NULL, words_total = 20000 WHERE id = 1").run();
    book = db.prepare("SELECT * FROM books WHERE id = 1").get();
    result = preflightSubmission(db, book);
    assert.equal(result.checks.find((c) => c.id === "words").ok, true, "null target 应回退 2 万");
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("0.9 大纲缺失时 detail 说明缺什么类型 + fix 指路", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-nooutline-"));
  const bookPath = makeBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    // 删掉全部大纲
    rmSync(join(bookPath, "大纲", "卷纲_第一卷.md"), { force: true });
    rmSync(join(bookPath, "大纲", "目录_前12章.md"), { force: true });
    const book = insertBookRows(db, bookPath);
    const result = preflightSubmission(db, book);
    const outline = result.checks.find((c) => c.id === "outline");
    assert.equal(outline.ok, false);
    assert.ok(outline.fix, "缺大纲应带 fix");
    // packageSubmission 应抛 preflight_failed 而不是产出一个残缺包（确认已全勾，
    // 挡住它的必须是 preflight 而不是确认 gate）
    assert.throws(
      () => packageSubmission(db, book, { confirmations: [true, true, true, true] }),
      (error) => error.code === "preflight_failed");
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

// ── 0.10 确认 gate：防误投（一次评估机会） ─────────────────────────────
test("0.10 package 必须带 4 条人工确认，非全 true 拒绝并落盘审计", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-confirm-"));
  const bookPath = makeBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    const book = insertBookRows(db, bookPath);

    // 缺 confirmations → 拒绝（老调用方式不能静默通过）
    assert.throws(() => packageSubmission(db, book, { channel: "七猫" }),
      (error) => error.code === "confirmations_required");
    // 有 false → 拒绝
    assert.throws(() => packageSubmission(db, book, { channel: "七猫", confirmations: [true, true, false, true] }),
      (error) => error.code === "confirmations_incomplete");
    // 长度不对 → 拒绝
    assert.throws(() => packageSubmission(db, book, { channel: "七猫", confirmations: [true, true, true] }),
      (error) => error.code === "confirmations_incomplete");

    // 全 true → 成功，且确认记录落盘 _pipeline/confirmations.json（审计）
    const packaged = packageSubmission(db, book, { channel: "七猫", confirmations: [true, true, true, true] });
    const auditFile = join(bookPath, "_pipeline", "confirmations.json");
    assert.ok(existsSync(auditFile), "确认记录必须落盘");
    const audit = JSON.parse(readFileSync(auditFile, "utf8"));
    assert.ok(Array.isArray(audit.items) && audit.items.length === 1);
    assert.equal(audit.items[0].package_path, packaged.path);
    assert.equal(audit.items[0].confirmations.length, 4);
    assert.ok(audit.items[0].at);
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("0.11 endgame_findings 含 blocking=true 时阻断 preflightSubmission 与 packageSubmission", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-endgame-"));
  const bookPath = makeBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    writeFileSync(join(bookPath, "_pipeline", "endgame_findings.json"), JSON.stringify({
      schema_version: 1,
      items: [{ source: "N19", tool: "prose-quality", severity: "blocking", blocking: true, message: "文笔AI套话超标" }],
    }), "utf8");
    const book = insertBookRows(db, bookPath, `无重名书_${Date.now()}`);
    const preflight = preflightSubmission(db, book);
    assert.equal(preflight.ready, false);
    const findingsCheck = preflight.checks.find((c) => c.id === "findings");
    assert.equal(findingsCheck.ok, false);
    assert.match(findingsCheck.detail, /终审\/N18\/N19 阻塞 1/);
    assert.throws(
      () => packageSubmission(db, book, { confirmations: [true, true, true, true] }),
      (error) => error.code === "preflight_failed",
    );
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("0.12 全局拒稿台账与同库同名重复送审阻断 one_editor 预检", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-dup-"));
  const bookPath = makeBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    // 1. 撞车 submission-outcomes.json 已拒稿书名「顶职」
    const dupLedgerBook = insertBookRows(db, bookPath, "顶职");
    const pre1 = preflightSubmission(db, dupLedgerBook);
    assert.equal(pre1.ready, false);
    assert.equal(pre1.checks.find((c) => c.id === "one_editor").ok, false);

    // 2. 撞车同库其他已投稿作品
    const siblingPath = makeBook(join(root, "sib"));
    const uniqTitle = `同库重投测试_${Date.now()}`;
    const sibBook = insertBookRows(db, siblingPath, uniqTitle);
    db.prepare(`
      INSERT INTO submissions (book_id, channel, status, created_at)
      VALUES (?, '七猫', '已投稿', ?)
    `).run(sibBook.id, new Date().toISOString());

    const freshPath = makeBook(join(root, "fresh"));
    const freshBook = insertBookRows(db, freshPath, uniqTitle);
    const pre2 = preflightSubmission(db, freshBook);
    assert.equal(pre2.checks.find((c) => c.id === "one_editor").ok, false);
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});

test("0.13 packageSubmission 自动收集投稿包中的开书申报单与 docx 到 MANIFEST", () => {
  const root = mkdtempSync(join(tmpdir(), "wb-submit-ext-"));
  const bookPath = makeBook(root);
  const db = openDatabase({ dataDir: join(root, "data") });
  try {
    writeFileSync(join(bookPath, "投稿包", "开书申报单.md"), "# 七猫开书申报单\n", "utf8");
    writeFileSync(join(bookPath, "投稿包", "七猫投稿包_测试.docx"), "PK\x03\x04mock", "utf8");
    const book = insertBookRows(db, bookPath, `扩展打包测试_${Date.now()}`);
    const packaged = packageSubmission(db, book, { channel: "七猫", confirmations: [true, true, true, true] });
    const manifest = JSON.parse(readFileSync(join(bookPath, packaged.path, "MANIFEST.json"), "utf8"));
    const names = manifest.files.map((f) => f.name);
    assert.ok(names.includes("开书申报单.md"), JSON.stringify(names));
    assert.ok(names.includes("七猫投稿包_测试.docx"), JSON.stringify(names));
  } finally {
    db.close();
    rmSync(root, { recursive: true, force: true, maxRetries: 5, retryDelay: 100 });
  }
});
