import { test } from "node:test";
import assert from "node:assert/strict";
import { appendFileSync } from "node:fs";
import { join } from "node:path";
import { local, cycle, fills, source, account, market } from "./fixture.mjs";
import { actionKey, load } from "./evidence.mjs";
import { read } from "./archive.mjs";
import { change } from "./system.mjs";
import { record } from "./plans.mjs";
import { query, revisit, saveReview } from "./review.mjs";

function setup(t) {
  const ctx={...local(t),grants:["read","save"]};
  for (const id of ["S1","S2","R1"]) {
    const kind=id==="R1" ? "rules" : "strategies";
    assert.equal(change({...ctx,now:()=>1},kind,{id,operationId:"create",reason:"确认",
      data:{title:id,market,status:"active",limit:kind==="rules"?"10":undefined}}).phase,"committed");
  }
  assert.equal(record({...ctx,now:()=>2},{id:"P1",operationId:"plan",reason:"计划",
    data:{account,market,direction:"long",thesis:"突破"}}).phase,"committed");
  return ctx;
}

async function prepare(ctx,rows) {
  const batch=source(rows,130);
  delete batch.meta.settlement;
  const loaded=await load(ctx,{sources:[batch],save:true});
  assert.equal(loaded.phase,"committed",loaded.reason);
  return loaded.value;
}
function save(ctx,value,id,index,options={},previous) {
  const trade=value.cases[index];
  const assessment={judgment:"判断依据不足",plan:"对照开仓计划",execution:"逐笔核对 R1",result:"见周期净额与缺口"};
  const result=saveReview(ctx,value,{id,operationId:previous?"correct":"review",reason:"复查",
    body:"交易复查",previous,selections:[{caseKey:trade.key,planId:null,assessment,...options}]});
  assert.equal(result.phase,"committed",result.reason);
  return result.ref;
}
const coverage = result=>result.value.cases.map(c=>c.coverage);

test("S13 五种关联反查，两次完整评价只计一次，局部不拼接",async t=>{
  const ctx=setup(t);
  const [start,end]=cycle(1);
  const add={...start,tid:"90",time:35,startPosition:"10",sz:"2"};
  const v=await prepare(ctx,[...cycle(0),start,add,{...end,startPosition:"12",sz:"12"},...cycle(2),cycle(3)[0]]);
  for(const id of ["A","B"]) save(ctx,v,id,0,{planId:"P1",strategyId:"S1",decisions:{"1":{time:9}}});
  save(ctx,v,"C",1,{actionKeys:[actionKey(v.cases[1].actions[1])]});
  const all=query(ctx,v);
  assert.deepEqual(coverage(all),["完整复盘","部分复盘","未复盘","未平仓"]);
  for(const filter of [{market,tid:"1"},{strategyId:"S1"},{planId:"P1"},{market,batch:v.result.refs[0],row:0},
    {ruleId:"R1",market,tid:"1"}]) {
    const {hits}=query(ctx,v,filter).value;
    assert.deepEqual(hits.map(h=>h.ref.id),["A","B"]);
    assert.equal(hits[0].actions[0].row,0);
    assert.equal(hits[0].actions[0].batch,v.result.refs[0]);
  }
  assert.equal(all.value.groups[0].count,1);
});
test("S24 同窗纠正只认当前修订，S27 损坏不回退",async t=>{
  const ctx=setup(t),v=await prepare(ctx,[...cycle(0),...cycle(1)]);
  const first=save(ctx,v,"A",0);
  save(ctx,v,"A",1,{},first);
  assert.deepEqual(coverage(query(ctx,v)),["未复盘","完整复盘"]);
  assert.equal(query(ctx,v,{market,tid:"1"}).value.hits[0].current,false);
  appendFileSync(join(ctx.root,"study/self/reviews/A/2.md"),"x");
  assert.deepEqual(coverage(query(ctx,v)),["待核","待核"]);
  assert.equal((await revisit(ctx,"A",first)).value.original.result.fills,4);
});
test("S19 策略反查不披露撤权对象，损坏有缺口",async t=>{
  const ctx=setup(t),v=await prepare(ctx,cycle(0));
  for (const id of ["A","B","C"]) save(ctx,v,id,0,{strategyId:"S1"});
  appendFileSync(join(ctx.root,"study/self/reviews/C/1.md"),"x");
  const result=query({...ctx,access:(_,id)=>id!=="B"},v,{strategyId:"S1"});
  assert.deepEqual(result.value.hits.map(h=>h.ref.id),["A"]);
  assert.ok(result.gaps.includes("damaged"));
});
test("S28 互斥归属不计入任一策略",async t=>{
  const ctx=setup(t),v=await prepare(ctx,cycle(0));
  for(const strategyId of ["S1","S2"]) save(ctx,v,strategyId,0,{strategyId});
  const {value}=query(ctx,v);
  assert.equal(value.closed,1);
  assert.equal(value.ambiguous,1);
  assert.equal(value.groups.length,0);
  assert.equal(value.hits.length,2);
});
test("S25 按修订、单位分组，费用未知不补零，子集排除其他策略",async t=>{
  const ctx=setup(t);
  ctx.scope={...ctx.scope,T:120};
  const unknown=cycle(3);
  delete unknown[0].feeToken;
  const v=await prepare(ctx,[...cycle(0,12),...cycle(1,-2),...cycle(2,8,"USDT"),...unknown,...cycle(4,90)]);
  v.cases.forEach((c,i)=>save(ctx,v,"A"+i,i,{strategyId:i===4?"S2":"S1"}));
  const {groups}=query(ctx,v,{strategyId:"S1"}).value;
  assert.equal(groups.length,1);
  const {count,defined,excluded,units}=groups[0];
  assert.deepEqual([count,defined,excluded],[4,3,1]);
  assert.deepEqual(units.map(u=>[u.unit,u.total,u.concentration,u.withoutLargest]),
    [["USDC","10","1","-2"],["USDT","8","1",null]]);
});
test("S23 边界平仓只在累计窗构成完整周期",async t=>{
  const ctx=setup(t);
  ctx.scope={...ctx.scope,T:20,asOf:40};
  const {value}=await load(ctx,{sources:[source([fills[0]],15)],save:true});
  save(ctx,value,"A",0);
  const next={...ctx,scope:{...ctx.scope,T:30,asOf:41}};
  const latest=await load(next,{sources:[source([fills[1]],40)],save:true});
  assert.equal((await load({...next,scope:{...next.scope,asOf:40}})).value.result.fills,1);
  const r=await revisit(next,"A");
  assert.deepEqual(["original","corrected","added","cumulative"].map(k=>r.value[k].result.cycles.count),[0,0,0,1]);
  assert.equal(r.value.added.result.fills,1);
  assert.deepEqual(coverage(query(next,latest.value)),["部分复盘"]);
});
test("S15 只存报告与必要原件受限均不自动补取",async t=>{
  const ctx=setup(t);
  const {value}=await load(ctx,{sources:[source()]});
  const input={id:"A",body:"资料不全",reason:"报告",operationId:"write",reportOnly:true,selections:[{planId:null}]};
  assert.equal(saveReview(ctx,value,input).phase,"committed");
  assert.equal((await revisit(ctx,"A")).reason,"report_only");
  const saved=await prepare(ctx,cycle(0));
  save(ctx,saved,"B",0);
  assert.equal((await revisit({...ctx,permitted:()=>false},"B")).reason,"restricted");
  assert.equal((await revisit({...ctx,scope:{...ctx.scope,T:80}},"B")).phase,"blocked");
  assert.equal(globalThis.fetch.mock.callCount(),0);
});
test("S12 无 ID 的同刻冲突不得跨原件反查或入样",async t=>{
  const ctx=setup(t);
  const row={...fills[0],tid:null};
  const {value}=await load(ctx,{sources:[source([row])],save:true});
  save(ctx,value,"A",0);
  const newer=await load(ctx,{sources:[source([{...row,note:"copy"}])]});
  const result=query(ctx,newer.value);
  assert.equal(result.value.disputed,2);
  assert.equal(result.value.closed,0);
  assert.equal(result.value.hits.length,0);
  assert.ok(result.gaps.includes("unverified"));
});
test("S13 仅正文转引不算完整，报告模式不妨碍另一份可复算报告",async t=>{
  const ctx=setup(t),v=await prepare(ctx,cycle(0));
  const input={id:"A",operationId:"a",reason:"回顾",body:"只看执行",selections:[{planId:null}]};
  assert.equal(saveReview(ctx,v,input).phase,"committed");
  assert.deepEqual(coverage(query(ctx,v)),["部分复盘"]);
  assert.equal(saveReview(ctx,v,{...input,id:"B",reportOnly:true}).phase,"committed");
  save(ctx,v,"C",0);
  assert.deepEqual(coverage(query(ctx,v)),["完整复盘"]);
});

test("S19 事后说明撤权后不返回备注引用，授权不足与空库无法区分",async t=>{
  const ctx=setup(t),v=await prepare(ctx,cycle(0));
  const limited={...ctx,access:kind=>kind!=="reviews"};
  const before=query(limited,v);
  record({...ctx,now:()=>30},{id:"Later",operationId:"p",reason:"补述",
    data:{account,market,direction:"long",mode:"recall",thesis:"事后说明"}});
  save(ctx,v,"A",0,{planId:"Later"});
  assert.equal(query(ctx,v).value.hits[0].actions[0].notes[0].ref.id,"Later");
  const denied={...ctx,access:(_,id)=>id!=="Later"};
  assert.equal(read(denied,"reviews","A").phase,"blocked");
  assert.ok(!JSON.stringify(query(denied,v)).includes("Later"));
  assert.deepEqual(query(limited,v),before);
  assert.deepEqual(coverage(before),["待核"]);
});

test("S27 反查精确核验计划、纪律和策略，损坏不计样本",async t=>{
  for(const [folder,id] of [["plans","P1"],["system/rules","R1"],["system/strategies","S1"]]) {
    const ctx=setup(t),v=await prepare(ctx,cycle(0));
    save(ctx,v,"A",0,{planId:"P1",strategyId:"S1",decisions:{1:{time:9}}});
    assert.equal(query(ctx,v).value.groups.length,1);
    appendFileSync(join(ctx.root,"study/self",folder,id,"1.md"),"x");
    const r=query(ctx,v);
    assert.deepEqual(coverage(r),["待核"]);
    assert.equal(r.value.cases[0].discipline,"证据不足");
    assert.equal(r.value.groups.length,0);
    assert.ok(r.gaps.includes("damaged"));
  }
});

test("S28 开仓时尚无策略，平仓归属不能覆盖整个周期",async t=>{
  const ctx=setup(t),v=await prepare(ctx,cycle(0));
  const created=change({...ctx,now:()=>15},"strategies",{id:"Late",operationId:"s",reason:"确认",
    data:{title:"新策略",status:"active",market}});
  assert.equal(created.phase,"committed");
  save(ctx,v,"A",0,{strategyId:"Late",decisions:{1:{time:9},2:{time:19}}});
  const {value}=query(ctx,v,{strategyId:"Late"});
  assert.equal(value.hits.length,1);
  assert.equal(value.closed,1);
  assert.equal(value.unassigned,1);
  assert.deepEqual(value.groups,[]);
});

test("S13 同一成交第二来源可反查，不能跨行、跨案例认领",async t=>{
  const ctx=setup(t),rows=[...cycle(0),...cycle(1)];
  const v=await prepare(ctx,rows);
  save(ctx,v,"A",0);
  const second=source(rows,140);
  second.meta.source="second";
  const newer=await load(ctx,{sources:[second],save:true});
  const batch=newer.writes[0].ref;
  const current=newer.value;
  assert.equal(current.cases[0].actions[0].evidence.length,2);
  assert.equal(query(ctx,current,{batch,row:0}).value.hits.length,1);
  assert.equal(query(ctx,current,{batch,row:2}).value.hits.length,0);
  assert.equal(query(ctx,current,{batch,row:0,role:"close"}).value.hits.length,0);
  assert.equal(query(ctx,current,{market,tid:"1"}).value.hits.length,1);
});
