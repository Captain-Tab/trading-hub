import { DatabaseSync } from "node:sqlite";
import { copyFileSync, constants, existsSync, lstatSync } from "node:fs";
import { join } from "node:path";
import { usesResearch, validDirectory, local, restore, schemaV2, transaction } from "./archive.mjs";
import { validId } from "./query.mjs";

// 仅用于已人工核对目录及来源清单的 v1 库。保留旧副本，提交后再独立核验和移出。
export function migrateArchive(root, accounts, memberships) {
  if (usesResearch(root)) throw Error("研究库已接管，旧库禁止迁移");
  const index = join(local(root,["data"],false),"social.sqlite");
  if (!lstatSync(index).isFile()) throw Error("索引路径无效");
  const db = new DatabaseSync(index);
  try {
    transaction(db, () => {
      if (db.prepare("PRAGMA user_version").get().user_version !== 1) throw Error("只接受 v1");
      db.exec(schemaV2);
      for (const {author,directory} of accounts) {
        if (!validId(author) || !validDirectory(directory) || directory === author ||
            !db.prepare("SELECT 1 FROM accounts WHERE author=?").get(author)) throw Error("账号映射无效");
        db.prepare("INSERT INTO directories VALUES(?,?)").run(author,directory);
      }
      if (db.prepare("SELECT author FROM accounts EXCEPT SELECT author FROM directories").get())
        throw Error("账号映射不完整");
      for (const row of db.prepare("SELECT * FROM posts").all()) {
        const {author,digest,id,body} = row;
        if (!/^[a-f0-9]{64}$/.test(digest)) throw Error("摘要无效");
        const {directory} = db.prepare("SELECT directory FROM directories WHERE author=?").get(author);
        const path = (name,create) => join(local(root,["study","account",name,"origin","x"],create),digest+".json");
        const source = path(author,false);
        const target = path(directory,true);
        if (!lstatSync(source).isFile()) throw Error("源文件无效");
        if (!existsSync(target)) copyFileSync(source,target,constants.COPYFILE_EXCL);
        if (!restore(root,db,{...row,conflict:0})) throw Error("迁移校验失败或目标冲突");
        db.prepare("INSERT INTO fingerprints VALUES(?,?,?)").run(id,body,row.conflict);
      }
      // v1 未记录单页归属，禁止按时间猜测；逐项核对外部传入的已确认关系。
      for (const {author,mode,start,stop,ids} of memberships) {
        const key = [author,mode,start,stop];
        if (!db.prepare("SELECT 1 FROM pages WHERE author=? AND mode=? AND start=? AND stop=?").get(...key))
          throw Error("未知窗口");
        for (const id of ids) {
          if (!db.prepare("SELECT 1 FROM posts WHERE id=? AND author=? AND published>=? AND published<?").get(id,author,start,stop))
            throw Error("来源与窗口不符");
          db.prepare("INSERT INTO membership VALUES(?,?,?,?,?)").run(...key,id);
        }
      }
      for (const row of db.prepare("SELECT * FROM pages").all()) {
        if (!memberships.some(m => ["author","mode","start","stop"].every(k => m[k] === row[k])))
          throw Error("缺少窗口清单");
      }
      db.exec(`INSERT INTO omissions SELECT author,mode,start,stop,NULL,'legacy-unresolved',gaps
        FROM pages WHERE gaps>0`);
    });
  } finally {
    db.close();
  }
}
