import { test } from "node:test";
import { execFileSync } from "node:child_process";
import assert from "node:assert/strict";
import { local } from "./fixture.mjs";

// 两次调用只通过获准的临时档案和交易库衔接。
function session(root,program) {
  const setup=`
    import assert from "node:assert/strict";
    import {account,market,scope,cycle,source} from "./fixture.mjs";
    import {record} from "./plans.mjs";
    import {change} from "./system.mjs";
    import {read} from "./archive.mjs";
    import {load} from "./evidence.mjs";
    import {evaluate,query,revisit,saveReview} from "./review.mjs";
    globalThis.fetch=()=>assert.fail("禁止出站");
    const ctx={root:process.argv[1],owner:account,scope,grants:["read","save"],access:()=>true,now:()=>300};
    const wider={...ctx,scope:{...scope,T:200,asOf:500},now:()=>600};
    const print=value=>console.log(JSON.stringify(value));
    async function ingest(context,rows,observedAt) {
      const funding={kind:"funding",raw:"[]",meta:{source:"sample",observedAt,complete:true}};
      const r=await load(context,{sources:[source(rows,observedAt),funding],save:true});
      assert.equal(r.phase,"committed",r.reason);
      return r.value;
    }
    function review(context,v,id,indices,params) {
      const selections=indices.map(i=>{
        const options={...params,caseKey:v.cases[i].key};
        const {value}=evaluate(context,v,options);
        const assessment={judgment:value.motive,plan:params.planId?"有计划，风险预算缺失":"无计划，无法验证",
          execution:"没有确认纪律，无法定责",result:value.net+" "+value.settlement+"，扣交易费"};
        return {...options,assessment};
      });
      const saved=saveReview(context,v,{id,operationId:"write",reason:"核对观察",body:"样本少，不能排除偶然性",selections});
      assert.equal(saved.phase,"committed",saved.reason);
      return saved.ref;
    }
  `;
  return JSON.parse(execFileSync(process.execPath,["--input-type=module","-e",setup+program,root],{
    cwd:new URL(".",import.meta.url),env:{NODE_NO_WARNINGS:"1"},encoding:"utf8"}));
}
test("S14 两会话从计划反查，扩窗不把新交易归给旧计划",t=>{
  const {root}=local(t);
  const initial=session(root,`
    const p=record({...ctx,now:()=>3},{id:"P1",operationId:"p",reason:"建计划",
      data:{market,account,direction:"long",thesis:"突破后延续，缺独立行情证据"}});
    assert.equal(p.phase,"committed");
    const v=await ingest(ctx,cycle(0),110);
    const ref=review(ctx,v,"A",[0],{planId:"P1",decisions:{"1":{time:9},"2":{time:19}}});
    print({ref,batch:v.cases[0].actions[0].batch});
  `);
  const result=session(root,`
    const latest=await ingest(wider,[...cycle(1,-30),...cycle(5,-80)],250);
    const {hits}=query(wider,latest,{planId:"P1"}).value;
    assert.equal(hits.length,1);
    const {ref,actions}=hits[0];
    const r=await revisit(wider,ref.id,ref);
    const {assessment}=read(ctx,"reviews",ref.id,ref).value.data.cases[0];
    const windows=["original","corrected","added","cumulative"].map(k=>r.value[k].result.cycles);
    print({ref,batch:actions[0].batch,rows:actions.map(a=>a.row),counts:windows.map(w=>w.count),
      totals:windows.map(w=>w.knownNet),assessment});
  `);
  assert.deepEqual(result.ref,initial.ref);
  assert.equal(result.batch,initial.batch);
  assert.deepEqual(result.rows,[0,1]);
  assert.deepEqual(result.counts,[1,2,1,3]);
  assert.deepEqual(result.totals,["98","68","-80","-12"]);
  assert.equal(Object.keys(result.assessment).length,4);
  console.log("S14",JSON.stringify(result));
});

test("S16 两会话按策略复查，反例使剔除最大盈利后由正转负",t=>{
  const {root}=local(t);
  const initial=session(root,`
    const s=change({...ctx,now:()=>1},"strategies",{id:"S1",operationId:"s",reason:"确认",
      data:{title:"检验收益是否依赖单笔",status:"active",market}});
    assert.equal(s.phase,"committed");
    const v=await ingest(ctx,[...cycle(0,100),...cycle(1,20)],110);
    review(ctx,v,"Old",[0,1],{planId:null,strategyId:"S1"});
    const {groups}=query(ctx,v,{strategyId:"S1"}).value;
    print({batch:v.cases[0].actions[0].batch,unit:groups[0].units[0]});
  `);
  const result=session(root,`
    const v=await ingest(wider,[...cycle(5,-40),...cycle(6,50)],250);
    review(wider,v,"New",[2],{planId:null,strategyId:"S1"});
    const {groups,unassigned,closed}=query(wider,v,{strategyId:"S1"}).value;
    assert.equal(groups[0].strategy.revision,1);
    assert.equal(v.result.window.fundingUSDC,"0");
    print({batch:v.cases[2].actions[0].batch,unit:groups[0].units[0],unassigned,closed});
  `);
  assert.equal(initial.unit.withoutLargest,"20");
  assert.deepEqual([result.closed,result.unassigned,result.unit.count],[4,1,3]);
  assert.deepEqual([result.unit.total,result.unit.withoutLargest],["80","-20"]);
  console.log("S16",JSON.stringify({initial,result}));
});

import { account,market,fills,cycle,source } from "./fixture.mjs";
import { saveAccount,selectAccount } from "./accounts.mjs";
import { actionKey,load,recordTradeNote,readTradeNotes } from "./evidence.mjs";

const ant={...market,dex:"xyz",coin:"ANT"};
const antRows=[
  {...fills[0],coin:"xyz:ANT",side:"A",sz:"8.71",px:"151"},
  {...fills[1],coin:"xyz:ANT",side:"B",sz:"1.99",px:"153.46",startPosition:"-8.71",closedPnl:"-4.8954"},
  {...fills[1],coin:"xyz:ANT",side:"B",tid:"3",sz:"6.72",px:"153.49",startPosition:"-6.72",closedPnl:"-16.7328"},
];
async function noteFixture(t,rows=antRows,m=ant) {
  const base=local(t);
  base.scope={...base.scope,markets:[m],asOf:500};
  const id="hl-main";
  assert.equal(saveAccount(base,{id,name:"主账户",...account,enabled:true}).phase,"committed");
  const ctx={...base,...selectAccount(base,id).value,grants:["read","save"]};
  const sources=[source(rows),{...source([]),kind:"funding"}];
  const saved=await load(ctx,{sources,save:true});
  assert.equal(saved.phase,"committed",saved.reason);
  const {value}=await load(ctx);
  const trade=value.cases[0];
  const selection={market:m,direction:trade.direction,caseKey:trade.key};
  const input={...selection,operationId:"first",speaker:"owner",kind:"motive",
    actionKeys:trade.actions.slice(1).map(actionKey),content:"担心还会突破，不想继续加仓，所以平仓"};
  const write=(extra={},context=ctx)=>recordTradeNote(context,value,{...input,...extra});
  const read=(extra={})=>readTradeNotes(ctx,value,{...selection,...extra});
  return {ctx,value,trade,input,write,read,sources,selection};
}

test("TN01 同单两笔平仓只存一次",async t=>{
  const {trade,write,read}=await noteFixture(t);
  assert.deepEqual(trade.actions.map(a=>a.role),["open","reduce","close"]);
  assert.equal(write().phase,"committed");
  assert.deepEqual(read().value.map(n=>n.actionKeys),[trade.actions.slice(1).map(actionKey).sort()]);
  assert.deepEqual(read({actionKeys:[actionKey(trade.actions[0])]}).value,[]);
});

test("TN02 同方向多周期先核对",async t=>{
  const {write,read}=await noteFixture(t,[...cycle(0),...cycle(1)].map(r=>({
    ...r,side:r.side==="B"?"A":"B",startPosition:r.side==="B"?"0":"-10",px:r.side==="A"?"90":"100",
  })),market);
  const result=write({caseKey:undefined,content:"那笔空单是怕突破才平的"});
  assert.equal(result.reason,"ambiguous");
  assert.equal(result.choices.length,2);
  assert.deepEqual(read().value,[]);
});

test("TN04 反手角色隔离及重复同步",async t=>{
  const rows=[{...fills[0],sz:"5"},{...fills[1],sz:"8",startPosition:"5"},
    {...fills[0],tid:"3",oid:"13",time:30,sz:"3",startPosition:"-3"}];
  const {ctx,write,value,sources,selection}=await noteFixture(t,rows,market);
  assert.equal(write().phase,"committed");
  const after=(await load(ctx,{sources,save:true})).value;
  assert.deepEqual(after.result.refs,value.result.refs);
  assert.deepEqual(after.result.window,value.result.window);
  assert.equal(readTradeNotes(ctx,after,selection).value.length,1);
  assert.equal(readTradeNotes(ctx,after,{caseKey:after.cases[1].key}).value.length,0);
});

test("TN12 拒绝记录、缺证据和跨账户",async t=>{
  const {ctx,write,read,input}=await noteFixture(t);
  assert.equal(write({refused:true}).phase,"skipped");
  assert.equal(write({actionKeys:[input.actionKeys[0],"missing"]}).phase,"pending");
  assert.equal(write({},{...ctx,owner:{...account,address:"0x"+"cd".repeat(20)}}).phase,"blocked");
  assert.equal(write({},{...ctx,access:k=>k!=="trade_notes"}).phase,"blocked");
  assert.deepEqual(read().value,[]);
});

const inclusion={subject:"Anthropic（ANT）",name:"Anthropic（ANT）纳入纳斯达克100指数",
  effectiveAt:"2026-12-21 美股开盘前",window:"2026-12-19 05:00 附近",timezone:"Asia/Shanghai"};
const reflection={kind:"reflection",operationId:"reflect",actionKeys:undefined,
  content:"138 附近应该考虑纳斯达克100纳入事件驱动的做多机会",event:inclusion};

test("TN03 推断和未成交意向不存动机",async t=>{
  const {write,read}=await noteFixture(t);
  for (const speaker of ["agent","intent"]) assert.equal(write({speaker}).phase,"skipped");
  assert.deepEqual(read().value,[]);
});

test("TN05 138 做多反思独立于 151 开空",async t=>{
  const {write,read,value}=await noteFixture(t);
  assert.equal(write().phase,"committed");
  assert.equal(write(reflection).phase,"committed");
  const rows=read().value;
  assert.equal(rows.length,2);
  const note=rows.find(n=>n.kind==="reflection");
  assert.deepEqual(note.event,inclusion);
  assert.match(note.content,/138/);
  assert.equal(rows.find(n=>n.kind==="motive").event,null);
  assert.deepEqual(value.cases.map(c=>c.direction),["short"]);
});

test("TN08 事件不明保留原话待确认",async t=>{
  const {write,read}=await noteFixture(t);
  const content="事件驱动才开的仓";
  assert.equal(write({content,event:{pending:true},actionKeys:['["open","1"]']}).phase,"committed");
  const [row]=read().value;
  assert.deepEqual(row.event,{pending:true});
  assert.equal(row.content,content);
});

test("TN16 补充事件只更新反思",async t=>{
  const {write,read}=await noteFixture(t);
  write();
  const first=write({...reflection,event:{pending:true},content:"错过事件机会"});
  const next=write({...reflection,operationId:"confirm",noteId:first.noteId,previous:1});
  assert.equal(next.revision,2);
  assert.deepEqual(read({versions:[first]}).value[0].event,{pending:true});
  assert.deepEqual(read().value.map(n=>n.event),[inclusion,null]);
});

import {syncChecks} from "../../service/lib/trading-data/store.mjs";
import {saveReview,revisit,evaluate} from "./review.mjs";

test("TN06 追加完整修订保留旧版",async t=>{
  const {write,read}=await noteFixture(t);
  const first=write();
  const second=write({operationId:"add",noteId:first.noteId,previous:1,content:"担心突破，也担心周末风险"});
  const third=write({operationId:"correct",noteId:first.noteId,previous:2,content:"主要是缺乏持仓依据"});
  assert.equal(third.revision,3);
  assert.match(read({versions:[first]}).value[0].content,/突破/);
  assert.match(read({versions:[second]}).value[0].content,/周末/);
  assert.equal(read().value[0].content,"主要是缺乏持仓依据");
});

test("TN07 重复请求与并发修正",async t=>{
  const {write,read}=await noteFixture(t);
  const {noteId}=write();
  const next={noteId,operationId:"another",previous:1,content:"补充"};
  assert.equal(write(next).revision,2);
  assert.equal(write({...next,operationId:"duplicate"}).phase,"unchanged");
  assert.equal(write({...next,operationId:"stale",content:"过期"}).reason,"revision_conflict");
  assert.equal(read().value[0].revision,2);
});

test("TN09 截止点排除同刻补录和其他周期",async t=>{
  const {ctx,write,selection}=await noteFixture(t);
  const {noteId}=write();
  write({noteId,operationId:"next",previous:1,content:"补充"},{...ctx,now:()=>400});
  for (const [asOf,expected] of [[200,[]],[400,[1]],[500,[2]]]) {
    const result=await load({...ctx,scope:{...ctx.scope,asOf}},{includeNotes:true,selection});
    assert.deepEqual(result.tradeNotes.value.map(n=>n.revision),expected);
  }
});

test("TN11 加减仓保留动机，同向重开不继承",async t=>{
  const {ctx,trade,write}=await noteFixture(t,[fills[0]],market);
  assert.equal(write({actionKeys:[actionKey(trade.actions[0])],content:"突破"}).phase,"committed");
  syncChecks({...ctx,scope:{...ctx.scope,markets:"allPerps"}},["fills"]);
  const position={coin:"BTC",szi:"10",observedAt:90};
  async function check(rows,qty="10") {
    const options={includeNotes:true,selection:{market,position:{...position,szi:qty}}};
    if (rows.length) await load(ctx,{sources:[source(rows)],save:true});
    return (await load(ctx,options)).tradeNotes;
  }
  const changes=[{...fills[0],time:12,tid:"4",sz:"1",startPosition:"10"},
    {...fills[1],time:15,tid:"5",sz:"1",startPosition:"11",closedPnl:"10"}];
  assert.equal((await check(changes)).value.length,1);
  assert.equal((await check([],"8")).phase,"pending");
  assert.deepEqual((await check([fills[1],cycle(1)[0]])).value,[]);
});

import {record} from "./plans.mjs";
import {DatabaseSync} from "node:sqlite";
import {join} from "node:path";

test("TN15 冻结引用，旧报告不注入后续备注，撤权拒绝",async t=>{
  const {ctx,value,write,selection}=await noteFixture(t);
  const plan=record(ctx,{id:"past",operationId:"plan",reason:"补录",body:"事后自述",
    data:{account:account,market:ant,direction:"short",mode:"recall",thesis:"回忆"}});
  assert.equal(plan.phase,"committed",plan.reason);
  const publish=(id,includeNotes)=>saveReview(ctx,value,{id,operationId:id,reason:"核对",body:"查看证据",
    selections:[{...selection,includeNotes}]});
  const old=publish("old",false);
  assert.equal(old.phase,"committed",old.reason);
  const first=write();
  const assessment=evaluate(ctx,value,{...selection,includeNotes:true}).value;
  assert.equal(assessment.motive,"未知");
  assert.equal(assessment.actions[0].notes[0].kind,"recall");
  assert.equal(assessment.tradeNotes.length,1);
  const report=publish("linked",true);
  assert.equal(report.phase,"committed",report.reason);
  write({noteId:first.noteId,previous:1,operationId:"changed",content:"后来修正"});
  assert.equal((await revisit(ctx,"old")).value.tradeNotes,undefined);
  const reopened=await revisit(ctx,"linked");
  assert.equal(reopened.value.tradeNotes[0].revision,1);
  assert.equal((await revisit({...ctx,access:k=>k!=="trade_notes"},"linked")).reason,"restricted");
});

test("TN17 区分无记录、权限不足及读取失败",async t=>{
  const {ctx,selection,write}=await noteFixture(t);
  const options={includeNotes:true,selection};
  assert.deepEqual((await load(ctx,options)).tradeNotes.value,[]);
  write();
  const denied=await load({...ctx,access:k=>k!=="trade_notes"},options);
  assert.deepEqual(denied.tradeNotes,{phase:"blocked",reason:"restricted"});
  const db=new DatabaseSync(join(ctx.root,"data/trading.sqlite"));
  try { db.exec("ALTER TABLE trade_notes RENAME COLUMN revision TO broken"); }
  finally { db.close(); }
  const failed=await load(ctx,options);
  assert.equal(failed.value.cases.length,1);
  assert.deepEqual(failed.tradeNotes,{phase:"blocked",reason:"unavailable"});
});

test("ANT 双入口同批回放：平仓说明、事件反思、修正与旧报告",async t=>{
  const {ctx,value,selection,write}=await noteFixture(t);
  const latest=()=>load(ctx,{selection,includeNotes:true});
  const exit=write();
  assert.equal(exit.phase,"committed");
  const response=write(reflection);
  assert.equal(response.phase,"committed");
  const current=await latest();
  assert.equal(current.tradeNotes.value.length,2);
  const report=saveReview(ctx,current.value,{id:"ant",operationId:"review",reason:"回放",body:"仅引用",
    selections:[{...selection,includeNotes:true}]});
  assert.equal(report.phase,"committed");
  const update=write({noteId:exit.noteId,previous:1,operationId:"revise",content:"缺乏继续持仓依据"});
  assert.equal(update.revision,2);
  const now=await latest();
  const old=(await revisit(ctx,"ant")).value;
  assert.equal(now.tradeNotes.value.find(n=>n.kind==="motive").revision,2);
  assert.equal(old.tradeNotes.find(n=>n.kind==="motive").revision,1);
  assert.equal(old.tradeNotes.find(n=>n.kind==="reflection").event.name,inclusion.name);
  assert.equal(old.original.cases[0].net,value.cases[0].net);
  assert.equal((await load(ctx)).tradeNotes,undefined);
});

import {read as readArchive,scan as scanArchive} from "./archive.mjs";

test("备注同量重开后拒绝旧回放和旧截止，历史查询仍可复查",async t=>{
  const {ctx,value,trade,write,selection}=await noteFixture(t,[fills[0]],market);
  assert.equal(write({actionKeys:[actionKey(trade.actions[0])],content:"上一轮"}).phase,"committed");
  const current={market,position:{coin:"BTC",szi:"10",observedAt:90}};
  const saved=await load(ctx,{sources:[source([fills[1],cycle(1)[0]],410)],save:true});
  assert.equal(saved.phase,"committed");
  syncChecks({...ctx,scope:{...ctx.scope,markets:"allPerps"}},["fills"]);
  assert.equal(readTradeNotes(ctx,value,current).phase,"pending");
  const options={includeNotes:true,selection:current};
  const old={...ctx,scope:{...ctx.scope,asOf:350}};
  assert.equal((await load(old,options)).tradeNotes.phase,"pending");
  assert.deepEqual((await load(ctx,options)).tradeNotes.value,[]);
  assert.equal((await load(old,{...options,selection})).tradeNotes.value[0].content,"上一轮");
});

test("备注同周期独立反思可分别修订和去重",async t=>{
  const {write,read}=await noteFixture(t);
  const first=write(reflection);
  const other={...reflection,operationId:"second",content:"拆单时需要核对仓位",event:null};
  const second=write(other);
  assert.equal(second.phase,"committed");
  assert.notEqual(first.noteId,second.noteId);
  assert.equal(write({...reflection,operationId:"edit",noteId:first.noteId,previous:1,content:"重新审视事件"}).revision,2);
  assert.equal(write({...other,operationId:"retry"}).phase,"unchanged");
  assert.equal(read().value.length,2);
  assert.equal(read().value.find(n=>n.noteId===second.noteId).revision,1);
});

test("备注整笔反思与本人明确指向平仓的反思均不填充开仓动机",async t=>{
  const {write,read,input,trade,value,ctx,selection}=await noteFixture(t);
  assert.equal(write(reflection).phase,"committed");
  assert.equal(write({kind:"reflection",operationId:"exit",content:"这次退出应先核对分批数量"}).phase,"committed");
  const rows=read().value;
  assert.ok(rows.every(n=>n.kind==="reflection"));
  assert.deepEqual(rows.map(n=>n.actionKeys.length).sort(),[input.actionKeys.length,trade.actions.length]);
  assert.equal(evaluate(ctx,value,{...selection,includeNotes:true}).value.motive,"未知");
});

test("备注撤权时读取和枚举报告均隐藏引用",async t=>{
  const {ctx,value,selection,write}=await noteFixture(t);
  write();
  const report=saveReview(ctx,value,{id:"linked",operationId:"link",reason:"核对",body:"查看证据",
    selections:[{...selection,includeNotes:true}]});
  assert.equal(report.phase,"committed");
  for (const denied of [{...ctx,access:k=>k!=="trade_notes"},{...ctx,notePermitted:()=>false}]) {
    assert.equal(readArchive(denied,"reviews","linked").reason,"restricted");
    assert.deepEqual(scanArchive(denied,"reviews").value,[]);
  }
});

test("备注损坏不回显正文",async t=>{
  const {ctx,write,read}=await noteFixture(t);
  write();
  const db=new DatabaseSync(join(ctx.root,"data/trading.sqlite"));
  try { db.prepare("UPDATE trade_notes SET payload=?").run("PRIVATE_NOTE_invalid_json"); }
  finally { db.close(); }
  assert.deepEqual(read(),{phase:"blocked",reason:"unavailable"});
});

test("当前仓位不能用受限的成交回放认领旧动机，资金费受限不影响归属",async t=>{
  const {ctx,trade,write,value}=await noteFixture(t,[fills[0]],market);
  assert.equal(write({actionKeys:[actionKey(trade.actions[0])],content:"上一轮"}).phase,"committed");
  const selection={market,position:{coin:"BTC",szi:"10",observedAt:90}};
  const check=async ref=>(await load({...ctx,permitted:key=>key!==ref},{includeNotes:true,selection})).tradeNotes;
  const synced=()=>syncChecks({...ctx,scope:{...ctx.scope,markets:"allPerps"}},["fills"]);
  synced();
  const funding=value.result.coverage.funding.sources[0].ref;
  assert.equal((await check(funding)).value[0].content,"上一轮");
  const saved=await load(ctx,{sources:[source([fills[1],cycle(1)[0]],410)],save:true});
  assert.equal(saved.phase,"committed");
  synced();
  assert.deepEqual((await check()).value,[]);
  assert.deepEqual(await check(saved.writes[0].ref),{phase:"pending",reason:"missing_evidence"});
  assert.deepEqual((await check()).value,[]);
});

test("同周期动机只归并明确的连续拆单，不混合不同决定",async t=>{
  const rows=[fills[0],{...fills[0],time:11,tid:"4",sz:"1",startPosition:"10"},
    {...fills[0],time:12,tid:"5",oid:"15",sz:"1",startPosition:"11"},
    {...fills[1],time:15,tid:"6",oid:"16",sz:"2",startPosition:"12",closedPnl:"20"},fills[1]];
  const {trade,write,read}=await noteFixture(t,rows,market);
  const keys=trade.actions.map(actionKey);
  assert.deepEqual(trade.actions.map(a=>a.role),["open","increase","increase","reduce","close"]);
  for (const pair of [[1,2],[2,3],[3,4]]) {
    assert.equal(write({actionKeys:pair.map(i=>keys[i])}).phase,"pending");
  }
  assert.deepEqual(read().value,[]);
  const split=write({actionKeys:keys.slice(0,2),content:"分批建仓"});
  assert.equal(split.phase,"committed");
  assert.equal(write({noteId:split.noteId,previous:1,operationId:"edit",actionKeys:keys.slice(0,2),content:"修正建仓原因"}).revision,2);
  assert.equal(write(reflection).phase,"committed");
  assert.equal(read().value.length,2);
});

test("订单号不能单独证明同一决定，缺号也不自动归并",async t=>{
  const rows=[fills[0],{...fills[0],time:11,tid:"4",sz:"1",startPosition:"10"},
    {...fills[0],time:12,tid:"5",sz:"1",startPosition:"11"},
    {...fills[1],time:15,tid:"6",oid:"11",sz:"2",startPosition:"12",closedPnl:"20"},fills[1]];
  const {trade,write,read}=await noteFixture(t,rows,market);
  const keys=trade.actions.map(actionKey);
  for (const pair of [[0,2],[2,3]]) {
    assert.deepEqual(write({actionKeys:pair.map(i=>keys[i])}),{phase:"pending",reason:"ambiguous"});
  }
  assert.deepEqual(read().value,[]);
  const missing=await noteFixture(t,antRows.map(row=>({...row,oid:undefined})));
  assert.deepEqual(missing.write(),{phase:"pending",reason:"ambiguous"});
  assert.deepEqual(missing.read().value,[]);
});
