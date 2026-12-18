import {readdirSync} from "node:fs";
import {test} from "node:test";
import assert from "node:assert/strict";
import {sandbox,scope} from "./fixture.mjs";
import {current} from "./current.mjs";

function setup(t) {
  const order = {coin:"xyz:NVDA",side:"B",sz:"2",limitPx:"128",reduceOnly:false};
  return {...sandbox(t),scope:{...scope,T:Date.now()+60000,asOf:Date.now()+60000,kinds:["positions","equity"],markets:"allPerps"},
    grants:["read","network","orders"],allowedDex:["","xyz"],
    fetchText:async ({type,dex})=>JSON.stringify(type==="frontendOpenOrders" ?
      (dex ? [order,{...order,side:"A",reduceOnly:true}] : []) :
      {assetPositions:[{position:{coin:dex?"xyz:NVDA":"BTC",szi:"1",entryPx:"120"}}],
        marginSummary:{accountValue:"100"}})};
}

test("04 native 与 xyz 独立，普通单与退出单均保留",async t=>{
  const ctx=setup(t);
  const result=await current(ctx,{dexes:["","xyz"],budget:4});
  assert.equal(result.calls,4);
  assert.equal(result.markets[""].state.positions[0].coin,"BTC");
  assert.deepEqual(result.markets.xyz.orders.rows.map(o=>o.exitOnly),[false,true]);
  assert.equal(result.markets.xyz.state.positions[0].coin,"xyz:NVDA");
  await assert.rejects(current({...ctx,grants:["read"]},{dexes:["xyz"],budget:1}),/restricted/);
});

test("05 超时与空仓不同，失败不推算权益",async t=>{
  const ctx=setup(t);
  ctx.fetchText=async ({dex})=>{
    if (dex) throw new Error("deadline");
    return '{"assetPositions":[]}';
  };
  const {markets}=await current(ctx,{dexes:["","xyz"],budget:2,orders:false});
  assert.deepEqual(markets[""].state.positions,[]);
  assert.equal(markets[""].state.equity,null);
  assert.equal(markets.xyz.state.issue,"timeout");
  assert.equal(markets.xyz.state.positions,undefined);
});

test("08 15 重核归零，无授权写入不产生文件",async t=>{
  const ctx=setup(t);
  const input={dexes:["xyz"],budget:2};
  assert.equal((await current(ctx,input)).markets.xyz.state.positions.length,1);
  ctx.fetchText=async ({type})=>type==="frontendOpenOrders"?"[]":'{"assetPositions":[]}';
  const {markets}=await current(ctx,input);
  assert.deepEqual(markets.xyz.state.positions,[]);
  assert.deepEqual(markets.xyz.orders.rows,[]);
  assert.deepEqual(readdirSync(ctx.root),[]);
});

test("20 过期范围不能发起当前查询",async t=>{
  const ctx=setup(t);
  ctx.scope={...ctx.scope,asOf:1};
  const send=t.mock.fn(ctx.fetchText);
  await assert.rejects(current({...ctx,fetchText:send},{dexes:["xyz"],budget:2}),/restricted/);
  assert.equal(send.mock.callCount(),0);
});

test("20 真实响应越过授权截止时丢弃，并停止后续委托请求",async t=>{
  const ctx=setup(t);
  const start=Date.now();
  t.mock.method(Date,"now",()=>start);
  ctx.scope={...ctx.scope,T:start+10,asOf:start+5};
  ctx.fetchText=async ()=>{
    Date.now.mock.mockImplementation(()=>start+5);
    return '{"assetPositions":[]}';
  };
  const result=await current(ctx,{dexes:["xyz"],budget:2});
  assert.equal(result.calls,1);
  assert.equal(result.markets.xyz.state.issue,"timeout");
  assert.equal(result.markets.xyz.orders.issue,"timeout");
});
