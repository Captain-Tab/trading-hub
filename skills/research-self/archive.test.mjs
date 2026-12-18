import { test } from "node:test";
import assert from "node:assert/strict";
import { appendFileSync, linkSync, mkdirSync, readdirSync, statSync, symlinkSync } from "node:fs";
import { join } from "node:path";
import { spawn, spawnSync, execFileSync } from "node:child_process";
import { local } from "./fixture.mjs";
import { read, publish, scan } from "./archive.mjs";

const first = { id: "R1", operationId: "one", reason: "创建", data: { title: "纪律", status: "active" } };
const save = (ctx, input = first) => publish(ctx, "rules", input);
const file = (ctx, n) => join(ctx.root, "study/self/system/rules/R1", n + ".md");

test("S17 丢失回执重试、过期更新和操作号冲突", t => {
  const ctx = local(t);
  const previous = save(ctx).ref;
  const next = { ...first, operationId: "two", previous, reason: "调整" };
  const result = save(ctx, next);
  assert.equal(result.ref.revision, 2);
  assert.deepEqual(save({ ...ctx, now: () => 500 }, next), result);
  assert.equal(save(ctx, { ...next, operationId: "three" }).phase, "blocked");
  assert.equal(save(ctx, { ...next, reason: "不同内容" }).phase, "blocked");
  assert.equal(read(ctx,"rules","R1").value.ref.revision, 2);
});

test("S18 私档权限、越界路径与 Git 排除", t => {
  const ctx = local(t);
  assert.equal(save({ ...ctx, access: () => false }).phase, "blocked");
  assert.equal(save(ctx,{ ...first, id: ".." }).phase, "blocked");
  assert.deepEqual(readdirSync(ctx.root), []);
  assert.equal(save(ctx).phase, "committed");
  assert.equal(statSync(file(ctx,1)).mode & 0o077, 0);
  assert.equal(statSync(join(ctx.root,"study/self")).mode & 0o077, 0);
  execFileSync("git", ["check-ignore", "-q", "study/self/system/rules/R1/1.md"], {cwd:new URL("../../",import.meta.url)});
  symlinkSync(ctx.root, join(ctx.root,"study/self/plans"));
  assert.equal(publish(ctx,"plans",first).phase,"blocked");
});

test("S19 授权后再检查损坏，不返回撤权对象和数量", t => {
  const ctx = local(t);
  save(ctx);
  for (const id of ["R2","R3"]) save(ctx, { ...first,id });
  appendFileSync(file(ctx,1), "x");
  const r = scan({ ...ctx,access: (_,id) => id !== "R2" }, "rules");
  assert.deepEqual(r.value.map(x=>x.ref.id),["R3"]);
  assert.deepEqual(r.gaps,["damaged"]);
  assert.ok(!JSON.stringify(r).includes("R2"));
});

test("S26 发布前写入失败不覆盖原报告", t => {
  const ctx = local(t);
  const previous = save(ctx).ref;
  mkdirSync(file(ctx,2));
  assert.notEqual(save(ctx,{ ...first,previous,operationId:"two" }).phase,"committed");
  assert.equal(read(ctx,"rules","R1",previous).phase,"preview");
});

test("S27 当前版损坏不可退回，历史精确读取仍可用", t => {
  const ctx = local(t);
  const previous = save(ctx).ref;
  save(ctx,{ ...first,previous,operationId:"two" });
  appendFileSync(file(ctx,2), "tamper");
  assert.equal(read(ctx,"rules","R1").phase,"blocked");
  assert.deepEqual(scan(ctx,"rules").value,[]);
  assert.deepEqual(read(ctx,"rules","R1",previous).value.ref,previous);
});

test("S20 两进程竞争同一父版仅提交一次", async t => {
  const ctx = local(t);
  const previous = save(ctx).ref;
  const url = new URL("./archive.mjs", import.meta.url).href;
  const run = operationId => new Promise((resolve,reject) => {
    const code = `import {publish} from "${url}";
      console.log(publish({root:${JSON.stringify(ctx.root)},access:()=>true},
        "rules",${JSON.stringify({...first,operationId,previous})}).phase)`;
    const proc = spawn(process.execPath,["--input-type=module","-e",code]);
    let result = "";
    proc.stdout.on("data", b=>result+=b);
    proc.on("error",reject);
    proc.on("close",code=>code ? reject(new Error(String(code))) : resolve(result.trim()));
  });
  assert.deepEqual((await Promise.all(["a","b"].map(run))).sort(), ["blocked","committed"]);
  assert.equal(read(ctx,"rules","R1").value.ref.revision,2);
});

test("S02 底层发布与规则入口遵守同一确认权限", t => {
  const ctx = { ...local(t), access: (_,id,action) => action !== "confirm" };
  for (const kind of ["rules","strategies"]) {
    const input = { ...first, data: { title:"纪律",status:"active" } };
    assert.equal(publish(ctx,kind,input).phase,"blocked");
    assert.equal(publish(ctx,kind,{...input,data:{...input.data,status:"candidate"}}).phase,"committed");
    assert.equal(publish(ctx,kind,input).phase,"blocked");
  }
});

test("S20 发布后清理前中断可回读同一回执，其他硬链接仍拒绝", t => {
  const ctx = local(t);
  const url = new URL("./archive.mjs", import.meta.url).href;
  const code = `import fs from "node:fs";
    import { syncBuiltinESMExports } from "node:module";
    import { publish } from "${url}";
    const link=fs.linkSync;
    fs.linkSync=(tmp,file)=>{link(tmp,file); process.exit(42)};
    syncBuiltinESMExports();
    publish({root:${JSON.stringify(ctx.root)},access:()=>true,now:()=>300},"rules",${JSON.stringify(first)});`;
  const child=spawnSync(process.execPath,["--input-type=module","-e",code]);
  assert.equal(child.status,42);
  const current=read(ctx,"rules","R1");
  assert.equal(current.phase,"preview");
  assert.deepEqual(save(ctx).ref,current.value.ref);
  const next=save(ctx,{...first,previous:current.value.ref,operationId:"two"});
  assert.equal(next.ref.revision,2);
  linkSync(file(ctx,2),join(ctx.root,"other.tmp"));
  assert.equal(read(ctx,"rules","R1").phase,"blocked");
});

test("16 直接发布本人决定也须本次明确确认",t=>{
  const ctx={...local(t),access:(_,id,action)=>action!=="confirm"};
  const input={...first,data:{mode:"plan",decision:"adopted"}};
  assert.equal(publish(ctx,"plans",input).phase,"blocked");
});
