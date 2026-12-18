import {test} from "node:test";
import assert from "node:assert/strict";
import {spawnSync} from "node:child_process";
import {publish,read} from "./archive.mjs";
import {local,account,market,source,fills} from "./fixture.mjs";
import {change,checkTrade} from "./system.mjs";
import {record} from "./plans.mjs";
import {load} from "./evidence.mjs";
import {evaluate,saveReview} from "./review.mjs";

function add(ctx,id,extra) {
  const result=change({...ctx,now:()=>1},"rules",{id,operationId:"one",reason:"规则",
    data:{title:id,status:"active",market,...extra}});
  assert.equal(result.phase,"committed");
}
function row(i,before,after,pnl="0") {
  return {...fills[0],time:i*10,tid:String(i),side:after>before?"B":"A",sz:String(Math.abs(after-before)),
    startPosition:String(before),closedPnl:pnl,fee:"0"};
}
async function assess(ctx,rows,options={}) {
  const r=await load(ctx,{sources:[source(rows)]});
  return evaluate(ctx,r.value,options);
}

test("S08 拆单盈利仍有一次超限，S21 空仓方向等于限额亏损仍符合",async t=>{
  const ctx=local(t);
  add(ctx,"R1",{limit:"2"});
  const trade=await assess(ctx,[row(1,0,1),row(2,1,2),row(3,2,3),{...row(4,3,0,"30"),oid:"12"}]);
  assert.equal(trade.value.net,"30");
  assert.equal(trade.value.actions.length,4);
  assert.equal(trade.value.orders,2);
  assert.deepEqual(trade.value.violations.map(a=>a.tid),["3"]);
  assert.equal(trade.value.motive,"未知");
  const loss=await assess(ctx,[row(1,0,-2),row(2,-2,0,"-30")]);
  assert.equal(loss.value.net,"-30");
  assert.equal(loss.value.actions[0].checks[0].result,"符合");
  assert.equal(loss.value.violations.length,0);
});
test("S09 局部规则按范围和证据分列",async t=>{
  const ctx=local(t);
  add(ctx,"R1",{limit:"3"});
  add(ctx,"R2",{title:"禁止计划外亏损加仓"});
  add(ctx,"R3",{market:{...market,coin:"ETH"},limit:"2"});
  const trade=await assess(ctx,[row(1,1,2)]);
  assert.deepEqual(trade.value.actions[0].checks.map(r=>r.result),["符合","证据不足","不适用"]);
  assert.equal(trade.value.full,false);
});
test("S06 S07 同一计划的两次加仓与下单后改动",async t=>{
  const ctx=local(t);
  const data={account,market,direction:"long",limit:"2",thesis:"突破"};
  const first=record({...ctx,now:()=>5},{id:"P",operationId:"p1",reason:"开仓",data});
  record({...ctx,now:()=>35},{id:"P",operationId:"p2",reason:"新依据",previous:first.ref,data:{...data,limit:"4"}});
  const rows=[row(1,0,1),row(2,1,3),row(3,3,1),row(4,1,3),row(5,3,0)];
  const options={planId:"P",decisions:{"1":{time:3},"2":{time:19},"4":{time:39}}};
  const trade=await assess(ctx,rows,options);
  assert.deepEqual(trade.value.actions.map(a=>a.plan?.ref.revision),[undefined,1,1,2,2]);
  assert.deepEqual([1,3].map(i=>trade.value.actions[i].plan.result),["违反","符合"]);
});
test("S22 新取得原件不改变旧截止的判断",async t=>{
  const ctx=local(t);
  const data={account,market,direction:"long",mode:"original",originalAt:5,thesis:"原件"};
  record({...ctx,verifyOriginal:()=>true},{id:"P",operationId:"p",reason:"补录",data});
  const options={planId:"P",decisions:{"1":{time:9}}};
  assert.equal((await assess(ctx,fills,options)).value.motive,"未知");
  const later={...ctx,scope:{...ctx.scope,asOf:400}};
  assert.equal((await assess(later,fills,options)).value.motive,"原件");
});
test("S22 底层发布不能把未核实的事后材料变为事前动机",async t=>{
  const ctx={...local(t),now:()=>150};
  const data={account,market,direction:"long",mode:"original",originalAt:5,thesis:"突破"};
  const input={id:"P",operationId:"p",reason:"事后补录",data};
  const options={planId:"P",decisions:{"1":{time:9}}};
  assert.equal(record(ctx,input).reason,"unverified_original");
  assert.equal(publish(ctx,"plans",input,()=>{}).reason,"unverified_original");
  assert.equal((await assess(ctx,fills,options)).value.motive,"未知");
  const verified={...ctx,verifyOriginal:()=>true};
  assert.equal(publish(verified,"plans",{...input,data:{...data,originalAt:151}}).phase,"blocked");
  assert.equal(record(verified,input).phase,"committed");
  assert.equal((await assess(ctx,fills,options)).value.motive,"突破");
});
test("S26 已提交交易后报告失败，授权重试不重复保存",async t=>{
  const ctx={...local(t),grants:["read","save"]};
  const loaded=await load(ctx,{sources:[source()],save:true});
  const input={id:"R",operationId:"a",reason:"复盘",body:"事实与反例"};
  const old=saveReview(ctx,loaded.value,input);
  assert.equal(old.phase,"committed");
  const next={...input,operationId:"b",previous:old.ref};
  const child=spawnSync(process.execPath,["--input-type=module","-e",`
    import fs from "node:fs";
    import {syncBuiltinESMExports} from "node:module";
    import {scope,account} from "./fixture.mjs";
    import {load} from "./evidence.mjs";
    import {saveReview} from "./review.mjs";
    const ctx={root:process.argv[1],owner:account,scope,grants:["read"],access:()=>true,now:()=>300};
    const loaded=await load(ctx);
    fs.linkSync=()=>process.exit(42);
    syncBuiltinESMExports();
    saveReview(ctx,loaded.value,JSON.parse(process.argv[2]));
  `,ctx.root,JSON.stringify(next)],{cwd:new URL(".",import.meta.url)});
  assert.equal(child.status,42);
  assert.deepEqual(read(ctx,"reviews","R").value.ref,old.ref);
  const denied=saveReview({...ctx,access:()=>false},loaded.value,next);
  assert.equal(denied.phase,"blocked");
  const again=await load(ctx,{sources:[source()],save:true});
  assert.equal(again.writes[0].ref,loaded.writes[0].ref);
  assert.equal(again.value.result.fills,2);
  const saved=saveReview(ctx,again.value,next);
  assert.equal(saved.ref.revision,2);
  assert.deepEqual(saveReview(ctx,again.value,next),saved);
  assert.deepEqual(read(ctx,"reviews","R").value.data.refs,[loaded.writes[0].ref]);
});
test("S07 仅知成交上限时不能把计划认作下单动机",async t=>{
  const ctx=local(t);
  const data={account,market,direction:"long",thesis:"突破",limit:"2"};
  record({...ctx,now:()=>9},{id:"P",operationId:"p",reason:"建计划",data});
  const result=await assess(ctx,fills,{planId:"P"});
  assert.equal(result.value.motive,"未知");
  assert.equal(result.value.actions[0].plan.result,"证据不足");
  assert.ok(result.gaps.includes("decision_time_unknown"));
});
test("S04 实际执行核对中冲突双方均不定责",async t=>{
  const ctx=local(t);
  for(const instruction of ["forbid","require"]) add(ctx,instruction,{instruction,trigger:"上破",action:"increase"});
  const x=await assess(ctx,[row(1,1,2)],{decisions:{1:{time:8,trigger:"上破"}}});
  assert.deepEqual(x.value.actions[0].checks.map(c=>c.result),["证据不足","证据不足"]);
  assert.equal(x.value.violations.length,0);
});

test("S04 无条件规则不随触发说明消失，只对同时适用的相反指令判冲突",async t=>{
  for (const [required,trigger,conflict] of [[undefined,undefined,true],[undefined,"上破",true],
    ["上破","上破",true],["上破","下破",false]]) {
    const ctx=local(t);
    add(ctx,"A",{action:"open",instruction:"forbid"});
    add(ctx,"B",{action:"open",instruction:"require",trigger:required});
    const result=await assess(ctx,fills,{decisions:{"1":{time:9,trigger}}});
    assert.equal(result.value.violations.length,conflict ? 0 : 1);
    assert.equal(result.value.actions[0].checks.filter(c=>c.reason==="规则冲突").length,conflict ? 2 : 0);
  }
});

test("S07 同刻修订不退回旧动机和旧限额，前后决策仍可分别验证",async t=>{
  const ctx=local(t);
  const data={account,market,direction:"long",thesis:"旧理由",limit:"1"};
  const old=record({...ctx,now:()=>1},{id:"P",operationId:"p1",reason:"计划",data});
  record({...ctx,now:()=>9},{id:"P",operationId:"p2",previous:old.ref,reason:"调整",
    data:{...data,thesis:"新理由",limit:"20"}});
  for (const [time,motive,result] of [[8,"旧理由","违反"],[9,"未知",undefined],[10,"新理由","符合"]]) {
    const r=await assess(ctx,fills,{planId:"P",decisions:{"1":{time}}});
    assert.equal(r.value.motive,motive);
    assert.equal(r.value.actions[0].plan?.result,result);
    if (time===9) assert.ok(r.gaps.includes("time_uncertain"));
  }
});

test("S08 禁止加仓按同一委托计一次，逐笔与再次超限证据保留",async t=>{
  const ctx=local(t);
  add(ctx,"ban",{action:"increase",instruction:"forbid"});
  add(ctx,"cap",{limit:"2"});
  const rows=[row(1,0,2),row(2,2,3),row(3,3,4),row(4,4,5),row(5,5,2),
    {...row(6,2,3),oid:"99"},row(7,3,0)];
  const decisions={2:{time:15},3:{time:15},4:{time:15},6:{time:55}};
  const r=await assess(ctx,rows,{decisions});
  assert.equal(r.value.actions.length,7);
  assert.deepEqual(r.value.violations.filter(v=>v.rule.id==="ban").map(v=>v.oid),["11","99"]);
  assert.deepEqual(r.value.violations.filter(v=>v.rule.id==="cap").map(v=>v.tid),["2","6"]);
});

test("16 19 决策至实际减仓之间采纳，不能追溯",async t=>{
  const ctx=local(t);
  let previous=null;
  for (const [time,decision] of [[2,"adopted"],[16,"candidate"],[19,"adopted"]]) {
    const result=record({...ctx,now:()=>time},{id:"P",operationId:"p"+time,reason:"演练",previous,
      data:{account,market,direction:"long",mode:"plan",decision,thesis:String(time)}});
    assert.equal(result.phase,"committed");
    previous=result.ref;
  }
  const view=await load(ctx,{sources:[source([fills[0],{...fills[1],sz:"5",closedPnl:"50"}])]});
  const inspect=time=>evaluate(ctx,view.value,{planId:"P",decisions:{"2":{time}}}).value.actions[1];
  assert.equal(inspect(18).plan.thesis,"2");
  assert.equal(inspect(19).plan,null);
  assert.equal(inspect(20).plan.thesis,"19");
});

test("07 同一规则在事前和实际加仓后判定一致",async t=>{
  const ctx={...local(t),ruleCoverage:"full"};
  add(ctx,"cap",{action:"increase",instruction:"forbid",limit:"10"});
  const result=await assess(ctx,[row(1,0,8),row(2,8,9),row(3,9,11)]);
  for (const [index,after] of [[1,"9"],[2,"11"]]) {
    const target={account,market,action:"increase",time:19,asOf:20,after};
    const preview=checkTrade(ctx,target).value[0];
    const actual=result.value.actions[index].checks[0];
    assert.equal(preview.result==="按当前纪律不可执行",actual.result==="违反");
  }
});
