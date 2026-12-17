import { test } from "node:test";
import assert from "node:assert/strict";
import { readdirSync } from "node:fs";
import { local, fills, cycle, source } from "./fixture.mjs";
import { load, select } from "./evidence.mjs";

test("S29 仅预览即使有保存和联网能力也不写入或联网",async t=>{
  const ctx={...local(t),grants:["read","save","network"],network:{funding:"history"}};
  const r=await load(ctx,{sources:[source()]});
  assert.equal(r.phase,"preview");
  assert.deepEqual(r.writes,[]);
  assert.equal(r.value.cases.length,1);
  assert.deepEqual(readdirSync(ctx.root),[]);
});
test("S09 局部动作缺开仓但未平仓",async t=>{
  const r=await load(local(t),{sources:[source([{...fills[0],startPosition:"1",sz:"1"}])]});
  assert.equal(r.value.cases[0].status,"open");
  assert.deepEqual(r.value.cases[0].gaps,["missing_open","open_end"]);
});
test("S10 反手两种角色共用同一成交，费用不拆",async t=>{
  const rows=[{...fills[0],sz:"5",fee:"0"},{...fills[1],sz:"8",startPosition:"5",fee:"6"},
    {...fills[0],tid:"3",oid:"13",time:30,sz:"3",startPosition:"-3",fee:"0"}];
  const {value}=await load(local(t),{sources:[source(rows)]});
  const [a,b]=value.cases;
  assert.equal(value.result.window.fees,"6");
  assert.deepEqual([a.net,b.net],[null,null]);
  assert.deepEqual([a.actions[1].role,b.actions[0].role],["close","open"]);
  assert.equal(a.actions[1].batch,b.actions[0].batch);
  assert.equal(a.actions[1].row,b.actions[0].row);
  assert.deepEqual([a.actions[1].quantity,b.actions[0].quantity],["5","3"]);
});
test("S11 多候选拒绝自动认领，隔离另一账户",async t=>{
  const ctx=local(t), sources=[source([...cycle(0),...cycle(1)])];
  const result=await load(ctx,{sources});
  assert.equal(select(result.value).choices.length,2);
  const other={...ctx.owner,address:"0x"+"cd".repeat(20)};
  assert.equal((await load({...ctx,owner:other},{sources})).phase,"blocked");
});
test("S12 不同原件同毫秒且无成交 ID 不重复计",async t=>{
  const row={...fills[0],tid:null};
  const ctx=local(t);
  const {value}=await load(ctx,{sources:[source([row]),source([{...row,note:"copy"}])]});
  assert.equal(value.cases.length,0);
  assert.equal(value.result.disputed.length,2);
});
