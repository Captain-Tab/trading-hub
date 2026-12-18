import {test} from "node:test";
import assert from "node:assert/strict";
import {readdirSync} from "node:fs";
import {local,account,market} from "./fixture.mjs";
import {match,record} from "./plans.mjs";
import {change} from "./system.mjs";

const data = {account,market,direction:"long",thesis:"突破",invalidates:"跌破前低",limit:"2"};
const plan = {id:"P1",operationId:"a",data,reason:"初始"};
const target = {...data,planId:"P1",time:100};

test("S05 S18 未成交计划保存和缺项提醒，未建交易库",t=>{
  const ctx=local(t);
  const saved=record({...ctx,now:()=>90},plan);
  assert.ok(saved.gaps.includes("risk"));
  assert.equal(match(ctx,target).value.data.thesis,"突破");
  assert.deepEqual(readdirSync(ctx.root),["study"]);
  assert.equal(match(ctx,{...target,planId:null}).phase,"select");
});

test("S06 分时修订只改变后续计划，不改变纪律",t=>{
  const ctx=local(t);
  change({...ctx,now:()=>70},"rules",{id:"R1",operationId:"a",reason:"上限",
    data:{title:"上限",market,limit:"2",status:"active"}});
  const previous=record({...ctx,now:()=>90},plan).ref;
  const revised=record({...ctx,now:()=>105},{...plan,previous,operationId:"b",reason:"新材料",data:{...data,limit:"4"}});
  assert.ok(revised.gaps.includes("limit_conflict:R1"));
  assert.equal(match(ctx,target).value.data.limit,"2");
  assert.equal(match(ctx,{...target,time:110}).value.data.limit,"4");
});

test("S07 下单后、同刻、事后自述均不倒签",t=>{
  const ctx=local(t);
  for(const [at,mode] of [[101,"plan"],[102,"plan"],[110,"recall"]]) {
    record({...ctx,now:()=>at},{...plan,id:"P"+at,data:{...data,mode}});
  }
  const result=match(ctx,{...target,planId:null});
  assert.equal(result.value,null);
  assert.deepEqual(result.notes.map(n=>n.kind),["later","later","recall"]);
  assert.equal(match(ctx,{...target,planId:"P102",time:102}).notes[0].kind,"uncertain");
});

test("S22 证明原始时点后才采信，旧截止不纳入",t=>{
  const ctx=local(t);
  const original={...plan,data:{...data,mode:"original",originalAt:90}};
  assert.equal(record(ctx,original).phase,"blocked");
  assert.equal(record({...ctx,verifyOriginal:()=>true},original).phase,"committed");
  assert.equal(match(ctx,{...target,asOf:300}).value,null);
  assert.equal(match(ctx,{...target,asOf:301}).value.recordedAt,300);
});

test("S06 限额条件或例外待核时不报告确定冲突",t=>{
  const ctx=local(t);
  for (const [id,params] of [["A",{trigger:"事件触发"}],["B",{exception:"套保"}],["C",{}]]) {
    change({...ctx,now:()=>1},"rules",{id,operationId:"create",reason:"确认",
      data:{status:"active",title:id,market,limit:"2",...params}});
  }
  const result=record(ctx,{...plan,data:{...data,limit:"4"}});
  assert.deepEqual(result.gaps.filter(g=>g.startsWith("limit_conflict:")),["limit_conflict:C"]);
  assert.ok(result.gaps.includes("limit_unverified:A"));
  assert.ok(result.gaps.includes("limit_unverified:B"));
});

test("16 未采纳建议不影响选择，拒绝与取消不同",t=>{
  const ctx=local(t);
  let previous=null;
  function save(time,decision) {
    const result=record({...ctx,now:()=>time},{...plan,previous,operationId:"d"+time,data:{...data,mode:"plan",decision}});
    assert.equal(result.phase,"committed");
    previous=result.ref;
  }
  save(2,"adopted");
  save(16,"candidate");
  assert.equal(match(ctx,{...target,time:16}).value.recordedAt,2);
  assert.equal(match(ctx,{...target,time:19}).value.recordedAt,2);
  save(20,"rejected");
  assert.equal(match(ctx,target).value.recordedAt,2);
  save(21,"candidate");
  save(22,"adopted");
  assert.equal(match(ctx,target).value.recordedAt,22);
  save(23,"cancelled");
  assert.equal(match(ctx,target).value,null);
  assert.equal(match(ctx,{...target,planId:null}).phase,"preview");
  assert.equal(match(ctx,{...target,time:19}).value.recordedAt,2);
});

test("17 24 只存建议不探查纪律，不得倒签或自行确认",t=>{
  const ctx={...local(t),access:(kind,id,action)=>{
    assert.equal(kind,"plans");
    return action!=="confirm";
  }};
  const input={...plan,data:{...data,decision:"candidate",mode:"plan"}};
  const saved=record(ctx,input);
  assert.equal(saved.phase,"committed");
  assert.deepEqual(record(ctx,input).ref,saved.ref);
  assert.equal(match(ctx,{...target,time:400}).value,null);
  for (const extra of [{decision:"adopted"},{originalAt:10},{decision:"bad"}]) {
    const result=record(ctx,{...input,operationId:"b",previous:saved.ref,data:{...input.data,...extra}});
    assert.equal(result.phase,"blocked");
  }
});

test("16 候选不能剥掉决定字段作为旧格式直接生效",t=>{
  const ctx={...local(t),access:(_,id,action)=>action!=="confirm"};
  const candidate=record(ctx,{...plan,data:{...data,mode:"plan",decision:"candidate"}});
  const attempt=record(ctx,{...plan,operationId:"next",previous:candidate.ref});
  assert.equal(attempt.phase,"blocked");
  assert.equal(match(ctx,{...target,time:400}).value,null);
});
