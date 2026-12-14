import { spawnSync } from "node:child_process";
import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { parseArgs } from "node:util";
import { usesResearch, validDirectory, archive, bindAccount, charge, restriction, restore, savePage } from "./archive.mjs";
import { api, checked, fingerprint, inScope, PAGE, pagePath, parsePage, validId } from "./query.mjs";
import { envelope, POST_FIELDS } from "./client.mjs";

const modes = ["all","recent","timeline","counts","user","ids"];
const rootDir = fileURLToPath(new URL("../../",import.meta.url));

function members(db,{author,mode,from,to}) {
  return db.prepare(`SELECT p.* FROM posts p WHERE p.author=? AND p.published>=? AND p.published<?
    AND (?='ids' OR EXISTS (SELECT 1 FROM membership m WHERE m.id=p.id AND m.author=p.author
      AND m.mode=? AND m.start<=p.published AND m.stop>p.published)) ORDER BY p.published,p.id`)
    .all(author,from,to,mode,mode);
}

export function sync(opts, root = rootDir, request = api) {
  const fresh = !existsSync(resolve(root,"data/social.sqlite"));
  if (usesResearch(root) || (fresh && request === api)) {
    if (request !== api && opts.write) throw Error("自定义传输必须通过公共入口注入");
    const entry = fileURLToPath(new URL("../research-data/compat.py",import.meta.url));
    const input = JSON.stringify(opts);
    const args = ["-B",entry,root];
    if (opts.write === true) {
      if (!opts.job || !opts.usd || !opts.limit) throw Error("缺少授权的同步参数");
      args.push("--write-binding",createHash("sha256").update(input).digest("hex"));
    }
    const child = spawnSync("python3",args,{
      input,encoding:"utf8",maxBuffer:32*1024*1024
    });
    if (child.status !== 0) throw Error(child.stderr?.trim() || "研究库不可用");
    return JSON.parse(child.stdout);
  }
  const {job,mode="all",write=false} = opts;
  const handle = opts.handle?.toLowerCase();
  if (opts.directory !== undefined && !validDirectory(opts.directory)) throw Error("账号目录无效");
  if (!modes.includes(mode) || !/^[a-zA-Z0-9_]{1,15}$/.test(handle || "")) throw Error("账号或模式无效");
  const from = Date.parse(opts.from);
  const to = Date.parse(opts.to);
  if (mode !== "user" && (!(from < to) || !opts.from.endsWith("Z") || !opts.to.endsWith("Z"))) throw Error("请指定有效的 UTC 起止时间");
  const db = archive(root,write);
  const result = {handle, mode, requests:0, posts:[], gaps:0, issues:[]};
  function fetch(path,cost,count=0) {
    if (!write || !job || !opts.usd || !opts.limit) throw Error("缺少授权的同步参数或本地资料不足");
    result.reserved = charge(db,job,{usd:opts.usd,posts:Number(opts.limit)},cost,count);
    result.requests++;
    return request(path);
  }
  try {
    const saved = db.prepare("SELECT author,directory FROM accounts JOIN directories USING(author) WHERE handle=? COLLATE NOCASE").get(handle);
    if (saved && opts.directory && saved.directory !== opts.directory) throw Error("账号已有不同目录");
    let author = saved?.author;
    if (!author || mode === "user") {
      const {data} = fetch("/2/users/by/username/"+handle,"0.010");
      if (!validId(data?.id) || data.username?.toLowerCase() !== handle.toLowerCase() ||
          (saved && author !== data.id)) throw Error("账号身份不符");
      author = data.id;
      result.directory = bindAccount(root,db,handle,author,opts.directory);
    }
    result.author = author;
    result.directory ??= saved.directory;
    if (mode === "user") return {...result,phase:"complete"};
    const scope = {mode,author,from,to,handle};
    if (mode === "counts") {
      const reply = fetch(pagePath(scope),"0.010");
      if (!Number.isSafeInteger(reply.meta?.total_tweet_count) || reply.errors?.length) throw Error("计数不可用");
      return {...result,count:reply.meta.total_tweet_count,phase:reply.meta.next_token?"partial":"complete",partial:!!reply.meta.next_token};
    }
    const ids = [...new Set(opts.ids?.split(",") || [])];
    if (mode === "ids") {
      if (!ids.length || !ids.every(validId)) throw Error("帖子 ID 无效");
      for (const id of ids) {
        const reason = restriction(db,author,id);
        if (reason) {
          result.issues.push({id,reason});
          continue;
        }
        const row = db.prepare("SELECT * FROM posts WHERE id=?").get(id);
        if (row && (row.conflict || restore(root,db,row))) continue;
        if (db.prepare("SELECT conflict FROM fingerprints WHERE id=?").get(id)?.conflict) {
          result.issues.push({id,reason:"conflict"});
          continue;
        }
        if (!write) continue;
        const {data} = fetch("/2/tweets/"+id+"?"+new URLSearchParams({"tweet.fields":POST_FIELDS}),"0.005",1);
        if (!inScope(data,scope) || data.id !== id) {
          result.issues.push({id,reason:"out-of-scope"});
          continue;
        }
        const item = envelope(data);
        const issues = [];
        const entries = checked(item,id,issues) ? [item] : [];
        result.issues.push(...savePage(root,db,scope,{entries,issues,fingerprints:fingerprint(item),next:""}));
      }
    } else {
      // 扩展时间窗时只查询已有区间之外的部分；未完成区间沿用原游标。
      const rows = db.prepare("SELECT * FROM pages WHERE author=? AND mode=? AND stop>? AND start<? ORDER BY start").all(author,mode,from,to);
      const ranges = [];
      let start = from;
      for (const row of rows) {
        if (row.start > start) ranges.push([start,row.start]);
        if (row.cursor) {
          if (row.start < from || row.stop > to) throw Error("请先按原窗口恢复未完成分页");
          ranges.push([row.start,row.stop,row]);
        }
        start = Math.max(start,row.stop);
      }
      if (start < to) ranges.push([start,to]);
      if (write && ranges.some(range => range[2])) {
        const committed = members(db,scope).filter(row => !row.conflict && !restriction(db,author,row.id));
        if (committed.some(row => !restore(root,db,row))) throw Error("已提交原件缺失或摘要不符，暂停恢复");
      }
      let remaining = Number(opts.pages || 1);
      if (!Number.isSafeInteger(remaining) || remaining < 1) throw Error("页数无效");
      for (const [left,right,existing] of ranges) {
        const part = {...scope,from:left,to:right};
        let prior = existing;
        if (!write) { result.incomplete = true; continue; }
        do {
          if (!remaining) { result.incomplete = true; break; }
          const page = parsePage(fetch(pagePath(part,prior?.cursor),"0.050",PAGE),part);
          savePage(root,db,part,page,prior);
          remaining--;
          if (!page.next) break;
          prior = db.prepare("SELECT * FROM pages WHERE author=? AND mode=? AND start=? AND stop=?").get(author,mode,left,right);
        } while (true);
      }
    }
    if (mode !== "ids") {
      result.issues = db.prepare(`SELECT id,reason,amount FROM omissions
        WHERE author=? AND mode=? AND stop>? AND start<? ORDER BY rowid`).all(author,mode,from,to);
      result.gaps = result.issues.reduce((total,issue) => total+issue.amount,0);
    }
    const rows = members(db,scope);
    for (const row of rows) {
      if (mode === "ids" && !ids.includes(row.id)) continue;
      const item = restore(root,db,row);
      if (!item) {
        const reason = row.conflict ? "conflict" : restriction(db,author,row.id) ?? "unverified";
        if (!result.issues.some(issue => issue.id === row.id && issue.reason === reason)) {
          result.gaps++;
          result.issues.push({id:row.id,reason});
        }
        continue;
      }
      result.posts.push({id:row.id,at:item.post.created_at,digest:row.digest,
        ...(opts.text ? {text:item.text} : {})});
    }
    if (mode === "ids") result.gaps = ids.length-result.posts.length;
    result.partial = !!(result.gaps || result.incomplete || result.issues.length);
    return {...result,phase:result.partial?"partial":"complete"};
  } finally {
    db.close();
  }
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  try {
    const options = Object.fromEntries("job mode handle directory from to ids usd limit pages".split(" ").map(k=>[k,{type:"string"}]));
    const {values} = parseArgs({options:{...options,write:{type:"boolean"},text:{type:"boolean"}}});
    const output = sync(values);
    console.log(JSON.stringify(output));
    if (output.partial) process.exitCode=2;
  } catch (error) {
    console.error(error.message);
    process.exitCode=1;
  }
}
