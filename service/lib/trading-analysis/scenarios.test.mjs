import test from "node:test";
import assert from "node:assert/strict";
import {outcome,paths,risk} from "./scenarios.mjs";

const trade={direction:"long",entry:"100",size:"1",multiplier:"1"};
const setup={...trade,target:"105",stop:"97",cost:"1"};
test("10 退出和回吐，成本未知不报净值",()=>{
  const exits=[{price:"110",size:"5"},{price:"105",size:"5"}];
  const result=outcome({...trade,size:"10",exits,cost:"3",reference:"110"});
  assert.deepEqual([result.gross,result.net,result.giveback],["75","72","25"]);
  assert.equal(outcome({...trade,direction:"short",exits:[{price:"100.01",size:"1"}]}).net,null);
  assert.throws(()=>outcome({...trade,exits}));
});
test("11 触价、确认、先止损分列",()=>{
  const r=paths(setup,[{touch:false},{touch:true,confirmed:false},
    {touch:true,confirmed:true,prices:["105"]},{touch:true,confirmed:true,prices:["96","110"]}]);
  assert.deepEqual([r.total,r.touched,r.entered,r.wins,r.losses],[4,3,2,1,1]);
});
test("12 同根双触不假设顺序",()=>{
  const r=paths(setup,[{touch:true,confirmed:true,prices:[{h:"106",l:"96"}]}]);
  assert.deepEqual([r.unknown,r.mean],[1,null]);
});
test("13 逐笔 MAE MFE 与净均值",()=>{
  const r=paths({...setup,target:"110"},[["98","106","105"],["101","97"]].map(prices=>({touch:true,confirmed:true,prices})));
  assert.deepEqual(r.results.map(x=>[x.mae,x.mfe,x.net]),[["2","6","4"],["3","1","-4"]]);
  assert.equal(r.mean,"0");
});
test("06 NVDA 多 ANT 空可同时亏损",()=>{
  const close=(direction,price)=>outcome({...trade,direction,exits:[{price,size:"1"}]}).gross;
  assert.deepEqual([close("long","90"),close("short","110")],["-10","-10"]);
});

test("23 数量与权益风险分开，不默认补预算",()=>{
  const result=risk({...setup,size:"11",equity:"3300"});
  assert.equal(result.lossFraction,"0.01");
  assert.equal(result.maxGrossSize,null);
  assert.equal(risk({...setup,direction:"short",target:"97",stop:"102",equity:"1000",riskFraction:"0.01"}).maxGrossSize,"5");
});

test("06 已有仓位按参考价计算剩余收益与回吐，成本仍决定退出盈亏",()=>{
  const holding={...trade,entry:"125.8",reference:"133.85",stop:"132.3",target:"138",size:"10"};
  const r=risk(holding);
  assert.deepEqual([r.grossLoss,r.grossReward,r.stopPnl],["15.5","41.5","65"]);
  assert.equal(risk({...holding,direction:"short",entry:"140",stop:"135",target:"130"}).stopPnl,"50");
  assert.throws(()=>risk({...holding,reference:null}),/invalid_levels/);
  assert.throws(()=>risk({...holding,stop:"134"}),/invalid_levels/);
  assert.throws(()=>paths(holding,[]),/invalid_levels/);
});
test("11 后续证据缺失不抹掉已知触价或入场",()=>{
  const r=paths(setup,[{touch:true},{touch:false},{touch:true,confirmed:true,gap:true},{}]);
  assert.deepEqual([r.total,r.touched,r.entered,r.unknown,r.mean],[4,2,1,1,null]);
  assert.deepEqual([r.touchKnown,r.confirmationKnown,r.excluded],[3,1,[0,2,3]]);
});
