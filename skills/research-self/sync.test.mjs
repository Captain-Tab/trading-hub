import { test } from "node:test";
import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { readAccount, saveAccount } from "./accounts.mjs";
import { account, fills, local } from "./fixture.mjs";
import { syncAccount } from "./sync.mjs";

const config = { id:"main", name:"主账户", ...account, enabled:true };

function setup(t, data = config) {
  const ctx = local(t);
  assert.equal(saveAccount(ctx,data).phase,"committed");
  const calls = [];
  const funding = [{time:15,delta:{coin:"BTC",usdc:"-1"}}];
  const rows = { userFillsByTime:[...fills], userFunding:funding };
  const fetchText = async ({type,startTime,endTime}) => {
    if (type==="allPerpMetas") return JSON.stringify([{universe:[{name:"BTC"}],collateralToken:0}]);
    if (type==="spotMeta") return JSON.stringify({tokens:[{index:0,name:"USDC"}]});
    calls.push([type,startTime]);
    return JSON.stringify(rows[type].filter(r=>r.time>=startTime && r.time<=endTime));
  };
  return {ctx,rows,calls,fetchText};
}

test("第一次同步、重复运行、同毫秒新成交和两个独立进度",async t=>{
  const {ctx,rows,calls,fetchText}=setup(t);
  const sync=()=>syncAccount(ctx.root,"main",{fetchText});
  const first=await sync();
  assert.deepEqual([first.fills,first.funding,first.saved,first.ok],[2,1,2,true]);
  calls.length=0;
  assert.equal((await sync()).saved,0);
  assert.deepEqual(calls,[["userFillsByTime",0],["userFillsByTime",20],["userFunding",0],["userFunding",15]]);
  rows.userFillsByTime.push({...fills[1],tid:"3"});
  rows.userFunding.push({time:25,delta:{coin:"BTC",usdc:"-2"}});
  const next=await sync();
  assert.deepEqual([next.fills,next.funding,next.saved,next.ok],[3,2,2,true]);
  assert.equal((await sync()).saved,0);
  assert.equal(existsSync(join(ctx.root,"study/self/reviews")),false);
});

test("资金费断网只保留成交进度，重跑补齐，冲突不报成功",async t=>{
  const {ctx,rows,fetchText}=setup(t);
  const partial=await syncAccount(ctx.root,"main",{fetchText:body=>{
    if(body.type==="userFunding") throw Error("offline");
    return fetchText(body);
  }});
  assert.deepEqual([partial.ok,partial.saved],[false,1]);
  const retry=await syncAccount(ctx.root,"main",{fetchText});
  assert.deepEqual([retry.ok,retry.saved,retry.funding],[true,1,1]);
  rows.userFillsByTime[1]={...fills[1],px:"999"};
  const conflict=await syncAccount(ctx.root,"main",{fetchText});
  assert.equal(conflict.ok,false);
  assert.equal(conflict.disputed,1);
  assert.equal((await syncAccount(ctx.root,"main",{fetchText})).saved,0);
});

test("停用、其他交易所和错误 ID 不触发请求",async t=>{
  for(const data of [{...config,enabled:false},{...config,exchange:"okx",uid:"123",address:undefined},config]){
    const {ctx,calls,fetchText}=setup(t,data);
    assert.equal((await syncAccount(ctx.root,data===config?"missing":"main",{fetchText})).ok,false);
    assert.equal(calls.length,0);
    assert.equal(existsSync(join(ctx.root,"data/trading.sqlite")),false);
  }
});

test("请求期间停用账户，不请求元数据，不保留响应",async t=>{
  const {ctx,calls,fetchText}=setup(t);
  const result=await syncAccount(ctx.root,"main",{fetchText:async body=>{
    const {ref}=readAccount(ctx,"main").value;
    assert.equal(saveAccount(ctx,{...config,enabled:false},ref).phase,"committed");
    return fetchText(body);
  }});
  assert.equal(result.reason,"restricted");
  assert.equal(calls.length,1);
  assert.equal(existsSync(join(ctx.root,"data/trading.sqlite")),false);
});

test("无历史不写空批次，异常记录不推进进度，恢复后重新取数",async t=>{
  const {ctx,rows,fetchText,calls}=setup(t);
  const sync=()=>syncAccount(ctx.root,"main",{fetchText});
  rows.userFunding=[];
  rows.userFillsByTime=[];
  assert.equal((await sync()).saved,0);
  rows.userFillsByTime=[{...fills[0],px:"bad"},fills[1]];
  const bad=await sync();
  assert.deepEqual(bad.issues,["fills:page_gap"]);
  assert.equal(bad.saved,0);
  rows.userFillsByTime=fills;
  calls.length=0;
  assert.equal((await sync()).fills,2);
  assert.deepEqual(calls[0],["userFillsByTime",0]);
});

test("迟到的完整往返不改变期末仓位，回查仍能补齐",async t=>{
  const {ctx,rows,fetchText}=setup(t);
  const sync=opts=>syncAccount(ctx.root,"main",{fetchText,...opts});
  await sync();
  rows.userFillsByTime.splice(1,0,{...fills[0],tid:"3",time:15,startPosition:"10"},
    {...fills[1],tid:"4",time:16,startPosition:"20"});
  assert.equal((await sync()).fills,4);
  assert.equal((await sync({from:0})).saved,0);
  assert.equal((await sync({status:true})).fills,4);
});

test("断链不影响采集回执，单独报告质量问题",async t=>{
  const {ctx,rows,fetchText}=setup(t);
  rows.userFillsByTime[1]={...fills[1],startPosition:"11"};
  const result=await syncAccount(ctx.root,"main",{fetchText});
  assert.equal(result.ok,true);
  assert.ok(result.quality.includes("discontinuity"));
});

test("资金费金额修订无稳定 ID 时隔离，旧值与新值不相加",async t=>{
  const {ctx,rows,fetchText}=setup(t);
  await syncAccount(ctx.root,"main",{fetchText});
  rows.userFunding[0].delta.usdc="-2";
  const r=await syncAccount(ctx.root,"main",{fetchText});
  assert.deepEqual([r.ok,r.funding,r.disputed],[false,0,2]);
  for (const [amount,saved] of [["-2",0],["-1",0],["-3",1],["-3",0]]) {
    rows.userFunding[0].delta.usdc=amount;
    const again=await syncAccount(ctx.root,"main",{fetchText});
    assert.equal(again.saved,saved);
    assert.equal(again.funding,0);
    assert.equal(again.ok,false);
  }
});

test("并发互斥，空查询也留检查时间，状态查询不联网",async t=>{
  const {ctx,rows,fetchText,calls}=setup(t);
  rows.userFunding=[];rows.userFillsByTime=[];
  const sync=opts=>syncAccount(ctx.root,"main",{fetchText,...opts});
  const [a,b]=await Promise.all([sync(),sync()]);
  assert.equal(b.reason,"busy");
  calls.length=0;
  const info=await sync({status:true});
  assert.equal(info.checked.fills,a.T);
  assert.equal(calls.length,0);
});

test("最新研究补取后按实际取得时间读库，重复同一窗口复用，无授权不补取",async t=>{
  const {loadLatest}=await import("./evidence.mjs");
  const {selectAccount}=await import("./accounts.mjs");
  const {ctx,fetchText,calls}=setup(t);
  const accountCtx={...ctx,...selectAccount(ctx,"main").value,fetchText,grants:["read","network","save"]};
  accountCtx.scope={...accountCtx.scope,markets:"allPerps",T:200,asOf:200};
  const r=await loadLatest(accountCtx);
  assert.equal(r.value.result.fills,2);
  assert.equal(r.value.result.scope.asOf,301);
  calls.length=0;
  assert.equal((await loadLatest(accountCtx)).value.result.fills,2);
  assert.equal(calls.length,0);
  const denied=await loadLatest({...accountCtx,grants:["read"],scope:{...accountCtx.scope,T:250}});
  assert.equal(denied.reason,"restricted");
  assert.equal(calls.length,0);
});

test("指定历史回查补齐默认窗口以外的记录",async t=>{
  const {ctx,rows,fetchText}=setup(t);
  rows.userFillsByTime[1]={...fills[1],time:200000000};
  const sync=opts=>syncAccount(ctx.root,"main",{fetchText,...opts});
  await sync();
  rows.userFillsByTime.splice(1,0,{...fills[0],time:30,tid:"3",startPosition:"10"});
  assert.equal((await sync()).fills,2);
  assert.equal((await sync({from:20})).fills,3);
});

test("同毫秒闭环保留原件并提示顺序未知",async t=>{
  const {ctx,rows,fetchText}=setup(t);
  rows.userFillsByTime[1]={...fills[1],time:10};
  const r=await syncAccount(ctx.root,"main",{fetchText});
  assert.ok(r.quality.includes("unknown_order"));
});

test("首次指定日期只补选定时段，不越界也不推进常规进度",async t=>{
  const {ctx,fetchText,calls}=setup(t);
  const r=await syncAccount(ctx.root,"main",{fetchText,from:18});
  assert.deepEqual([r.fills,r.funding,r.checked],[1,0,{}]);
  assert.ok(calls.every(([,start])=>start>=18));
  const next=await syncAccount(ctx.root,"main",{fetchText});
  assert.deepEqual([next.fills,next.funding,next.quality],[2,1,[]]);
});

test("最新研究等待中替换授权，停止后续请求，仅保留先前提交的批次",async t=>{
  const {loadLatest}=await import("./evidence.mjs");
  const {selectAccount}=await import("./accounts.mjs");
  for (const stop of [1,3,4]) {
    const {ctx,fetchText}=setup(t);
    const bound={...ctx,...selectAccount(ctx,"main").value,grants:["read","network","save"]};
    bound.scope={...bound.scope,markets:"allPerps",T:200,asOf:200};
    let count=0;
    bound.fetchText=async body=>{
      const raw=await fetchText(body);
      if (++count===stop) bound.grants=["read"];
      return raw;
    };
    const r=await loadLatest(bound);
    assert.deepEqual([count,r.phase,r.reason,r.sync.saved],[stop,"blocked","restricted",stop===4?1:0]);
    const local=await syncAccount(ctx.root,"main",{status:true});
    assert.equal(local.fills,stop===4?2:0);
    assert.deepEqual(local.checked,{});
  }
});
