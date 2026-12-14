import { DatabaseSync } from "node:sqlite";
import { createHash } from "node:crypto";
import { mkdirSync, readFileSync, writeFileSync, existsSync, lstatSync } from "node:fs";
import { join } from "node:path";
import { reserve } from "./budget.mjs";
import { checked, inScope, validId } from "./query.mjs";

const hash = s => createHash("sha256").update(s).digest("hex");

export function validDirectory(name) {
  return typeof name === "string" && /^[a-z0-9_\-\u4e00-\u9fff]{1,64}$/u.test(name);
}

export function local(root, parts, create) {
  let path = root;
  for (const part of parts) {
    if (!validDirectory(part)) throw Error("归档路径无效");
    path = join(path, part);
    if (create && !existsSync(path)) mkdirSync(path, {mode:0o700});
    if (existsSync(path) && !lstatSync(path).isDirectory()) throw Error("归档目录无效");
  }
  return path;
}

export function transaction(db, fn) {
  db.exec("BEGIN IMMEDIATE");
  try {
    const result = fn();
    db.exec("COMMIT");
    return result;
  } catch (error) {
    if (db.isTransaction) db.exec("ROLLBACK");
    throw error;
  }
}

export const schemaV2 = `
  CREATE TABLE directories(author TEXT PRIMARY KEY, directory TEXT NOT NULL UNIQUE COLLATE NOCASE);
  CREATE TABLE membership(author TEXT, mode TEXT, start INTEGER, stop INTEGER, id TEXT,
    PRIMARY KEY(author,mode,start,stop,id));
  CREATE INDEX membership_post ON membership(id,author,mode);
  CREATE TABLE omissions(author TEXT, mode TEXT, start INTEGER, stop INTEGER, id TEXT, reason TEXT, amount INTEGER);
  CREATE TABLE fingerprints(id TEXT PRIMARY KEY, body TEXT NOT NULL, conflict INTEGER DEFAULT 0);
  PRAGMA user_version=2;
`;

export function bindAccount(root, db, handle, author, alias) {
  return transaction(db, () => {
    const existing = db.prepare("SELECT directory FROM directories WHERE author=?").get(author);
    const directory = existing?.directory ?? alias ?? handle.toLowerCase();
    if (!validDirectory(directory)) throw Error("账号目录无效");
    if (alias && alias !== directory) throw Error("账号已有不同目录");
    if (!existing) {
      const path = local(root,["study","account",directory],false);
      if (existsSync(path)) throw Error("账号目录已存在，请先核对归属");
      db.prepare("INSERT INTO directories VALUES(?,?)").run(author,directory);
    }
    db.prepare("INSERT OR IGNORE INTO accounts VALUES(?,?)").run(handle,author);
    if (db.prepare("SELECT author FROM accounts WHERE handle=?").get(handle).author !== author)
      throw Error("账号身份冲突");
    return directory;
  });
}

export function usesResearch(root) {
  return ["research.active", "research.sqlite", "research.switching"].some(name =>
    lstatSync(join(root,"data",name), {throwIfNoEntry:false}) !== undefined);
}

export function archive(root, write) {
  if (usesResearch(root)) throw Error("研究库已接管，旧库入口已停用");
  const path = join(local(root, ["data"], write), "social.sqlite");
  if (existsSync(path) && !lstatSync(path).isFile()) throw Error("索引路径无效");
  const empty = !write && !existsSync(path);
  const db = new DatabaseSync(empty ? ":memory:" : path, {readOnly: !write && !empty});
  const version = db.prepare("PRAGMA user_version").get().user_version;
  if (version === 0 && (write || empty) && !db.prepare("SELECT 1 FROM sqlite_master").get()) {
    transaction(db, () => db.exec(`
      CREATE TABLE accounts(handle TEXT PRIMARY KEY, author TEXT NOT NULL);
      CREATE TABLE posts(id TEXT PRIMARY KEY, author TEXT, published INTEGER, obtained INTEGER,
        digest TEXT, body TEXT, conflict INTEGER DEFAULT 0);
      CREATE TABLE pages(author TEXT, mode TEXT, start INTEGER, stop INTEGER, cursor TEXT,
        history TEXT, gaps INTEGER, PRIMARY KEY(author,mode,start,stop));
      CREATE TABLE spending(job TEXT PRIMARY KEY, usd TEXT, posts INTEGER);
      CREATE TABLE events(id TEXT, version INTEGER, knownAt INTEGER, payload TEXT, PRIMARY KEY(id,version));
      ${schemaV2}
    `));
  } else if (version !== 2) {
    db.close();
    throw Error("未知数据库版本，保留原库");
  }
  return db;
}

export function charge(db, job, caps, price, posts) {
  return transaction(db, () => {
    const old = db.prepare("SELECT usd, posts FROM spending WHERE job=?").get(job);
    const total = reserve(old || {usd:"0",posts:0}, caps, price, posts);
    db.prepare("INSERT OR REPLACE INTO spending VALUES(?,?,?)").run(job,total.usd,total.posts);
    return total;
  });
}

function file(root, db, author, digest, create) {
  if (!validId(author) || !/^[a-f0-9]{64}$/.test(digest)) throw Error("归档身份无效");
  const {directory} = db.prepare("SELECT directory FROM directories WHERE author=?").get(author);
  const path = join(local(root, ["study","account",directory,"origin","x"],create),digest+".json");
  if (existsSync(path) && !lstatSync(path).isFile()) throw Error("归档原件无效");
  return path;
}

export function restriction(db,author,id) {
  return db.prepare(`SELECT reason FROM omissions WHERE author=? AND id=?
    AND reason IN ('BLOCK','REVIEW') ORDER BY reason LIMIT 1`).get(author,id)?.reason;
}

export function restore(root, db, row) {
  if (row.conflict || restriction(db,row.author,row.id)) return null;
  try {
    const raw = readFileSync(file(root,db,row.author,row.digest,false),"utf8");
    if (hash(raw) !== row.digest) return null;
    const item = JSON.parse(raw);
    if (item.post.author_id !== row.author || Date.parse(item.post.created_at) !== row.published) return null;
    return checked(item,row.id) ? item : null;
  } catch {
    return null;
  }
}

export function savePage(root, db, scope, page, prior) {
  const restricted = new Set(page.issues.filter(issue => ["BLOCK","REVIEW"].includes(issue.reason))
    .map(issue => issue.id));
  const records = page.entries.filter(item => !restricted.has(item.postId) &&
    !restriction(db,scope.author,item.postId)).map(item => {
    if (!inScope(item.post,scope)) throw Error("作者或时间不符");
    const raw = JSON.stringify(item);
    const digest = hash(raw);
    const path = file(root,db,scope.author,digest,true);
    if (!existsSync(path)) writeFileSync(path,raw,{flag:"wx",mode:0o600});
    if (hash(readFileSync(path)) !== digest) throw Error("原件摘要不符");
    return {item,digest};
  });
  return transaction(db, () => {
    const {author,mode,from,to} = scope;
    const key = [author,mode,from,to];
    const latest = db.prepare("SELECT cursor FROM pages WHERE author=? AND mode=? AND start=? AND stop=?").get(...key);
    if (latest?.cursor !== prior?.cursor) throw Error("同步进度已变化");
    const history = JSON.parse(prior?.history || "[]");
    if (page.next && history.includes(page.next)) throw Error("重复游标");
    // 先核对所有候选的正文指纹。受限正文永不入库，也不能掩盖同 ID 冲突。
    for (const {id,body} of page.fingerprints) {
      db.prepare(`INSERT INTO fingerprints(id,body) VALUES(?,?)
        ON CONFLICT(id) DO UPDATE SET conflict=1 WHERE body<>excluded.body`).run(id,body);
      db.prepare("UPDATE posts SET conflict=1 WHERE id=? AND body<>?").run(id,body);
    }
    const issues = [...page.issues];
    for (const item of page.entries) {
      const id = item.postId;
      const reason = restriction(db,author,id);
      if (reason && !restricted.has(id)) issues.push({id,reason});
      if (db.prepare("SELECT conflict FROM fingerprints WHERE id=?").get(id)?.conflict &&
          !issues.some(issue => issue.id === id && issue.reason === "conflict"))
        issues.push({id,reason:"conflict"});
    }
    for (const {item,digest} of records) {
      const id = item.postId;
      const body = hash(item.text);
      const old = db.prepare("SELECT * FROM posts WHERE id=?").get(id);
      const at = Date.parse(item.post.created_at);
      const conflict = db.prepare("SELECT conflict FROM fingerprints WHERE id=?").get(id).conflict;
      if (conflict || (old && (old.conflict || old.body !== body || old.author !== author || old.published !== at))) {
        db.prepare("UPDATE posts SET conflict=1 WHERE id=?").run(id);
        if (!issues.some(issue => issue.id === id && issue.reason === "conflict"))
          issues.push({id,reason:"conflict"});
        continue;
      }
      if (!old) {
        db.prepare("INSERT INTO posts VALUES(?,?,?,?,?,?,0)").run(id,author,at,Date.now(),digest,body);
      } else if (old.digest !== digest && !restore(root,db,old)) {
        db.prepare("UPDATE posts SET digest=?,obtained=? WHERE id=?").run(digest,Date.now(),id);
      }
      if (mode !== "ids") db.prepare("INSERT OR IGNORE INTO membership VALUES(?,?,?,?,?)").run(...key,id);
      // 显式补取已枚举的缺件后恢复其查询关联，禁止将单帖扩展为整窗覆盖。
      db.prepare(`INSERT OR IGNORE INTO membership SELECT author,mode,start,stop,id FROM omissions
        WHERE author=? AND id=? AND reason='UNVERIFIED' AND start<=? AND stop>?`).run(author,id,at,at);
      db.prepare("DELETE FROM omissions WHERE author=? AND id=? AND reason='UNVERIFIED' AND start<=? AND stop>?").run(author,id,at,at);
    }
    for (const {id,reason} of issues) {
      if (mode !== "ids" || ["BLOCK","REVIEW"].includes(reason))
        db.prepare("INSERT INTO omissions VALUES(?,?,?,?,?,?,1)").run(...key,id,reason);
    }
    if (mode !== "ids") {
      db.prepare("INSERT OR REPLACE INTO pages VALUES(?,?,?,?,?,?,?)")
        .run(...key,page.next,JSON.stringify([...history,page.next]),0);
    }
    db.prepare(`UPDATE pages SET gaps=(SELECT coalesce(sum(amount),0) FROM omissions o
      WHERE o.author=pages.author AND o.mode=pages.mode AND o.start=pages.start AND o.stop=pages.stop)
      WHERE author=?`).run(author);
    return issues;
  });
}

// 研究者的事前判断按版本追加，后续表现单独记录。
export function appendEvent(root, db, event) {
  const {id, version, knownAt, occurredAt, evidenceIds, subject, claim, type} = event;
  const known = Date.parse(knownAt);
  if (!id || !subject || !claim || !type || !(Date.parse(occurredAt) <= known) ||
      !Array.isArray(evidenceIds) || !evidenceIds.length) throw Error("事件信息不足");
  return transaction(db, () => {
    const last = db.prepare("SELECT version,knownAt,payload FROM events WHERE id=? ORDER BY version DESC LIMIT 1").get(id);
    if (version !== (last?.version || 0)+1 || (last && last.knownAt > known)) throw Error("事件版本冲突");
    let author = event.author;
    const previous = last && JSON.parse(last.payload);
    if (previous) {
      author ??= previous.author;
      for (const id of previous.evidenceIds) {
        const prior = db.prepare("SELECT author FROM posts WHERE id=?").get(id);
        if (!prior || (author != null && prior.author !== author) ||
            (previous.author != null && previous.author !== prior.author)) throw Error("前版事件作者不一致");
        author = prior.author;
      }
    }
    for (const ref of evidenceIds) {
      const row = db.prepare("SELECT * FROM posts WHERE id=?").get(ref);
      if (!row || row.published > known || !restore(root,db,row)) throw Error("事件证据缺失或时间错误");
      author ??= row.author;
      if (author !== row.author) throw Error("事件作者不一致");
    }
    db.prepare("INSERT INTO events VALUES(?,?,?,?)").run(id,version,known,
      JSON.stringify({...event,author,previousVersion:last?.version ?? null}));
  });
}
