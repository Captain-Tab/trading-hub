import test from "node:test";
import assert from "node:assert/strict";
import {compare} from "./opportunities.mjs";

const step=900000;
function sample(rows) {
  const bars=rows.map(([o,h,l,c],i)=>({t:i*step,T:(i+1)*step-1,s:"ETH",i:"15m",o,h,l,c}));
  return {symbol:"ETH",decision:0,end:rows.length*step,
    history:{symbol:"ETH",cutoff:rows.length*step,bars,missing:[],issues:[]}};
}
const flat=["100","101","99","100"];
const jump=["100","107","99","106"];
const drop=["100","101","93","94"];
const base={direction:"long",stop:"95",target:"105",cost:"1"};
const candidates=[
  {...base,id:"probe",mode:"now"},
  {...base,id:"deep",mode:"pullback",level:"97"},
  {...base,id:"break",mode:"breakout",level:"102"}
];
const run=(rows,plans=candidates)=>compare(sample(rows),plans);

test("同窗保留错过上涨与避开下跌，观望不计为交易",()=>{
  const r=run([flat,jump]);
  assert.deepEqual(r.map(x=>x.status),["wins","invalidated","invalidated","wait"]);
  assert.equal(r[0].netR,"0.8");
  assert.equal(r[1].move,"6");
  assert.equal(r[3].entered,false);
  assert.equal(run([flat,drop])[0].status,"losses");
  assert.equal(run([flat,drop])[2].move,"-6");
});
test("刺穿后收回与收盘突破互斥，下一根才允许入场",()=>{
  const plans=["reclaim","breakout"].map(mode=>({...base,id:mode,mode,level:mode==="reclaim"?"98":"102"}));
  const r=run([["100","104","97","100"],flat],plans);
  assert.equal(r[0].entryBar,step);
  assert.deepEqual([r[0].status,r[0].mae,r[0].mfe,r[1].status],["expired","1","1","unconfirmed"]);
  const short={...base,id:"fade",mode:"reclaim",level:"102",direction:"short",target:"95",stop:"105"};
  assert.equal(run([["100","103","98","100"],drop],[short])[0].status,"wins");
});
test("已确认后限价未触及、同根歧义和过期单分列",()=>{
  const plan={...base,id:"retry",mode:"reclaim",level:"99",limit:"98"};
  const signal=["100","101","97","100"];
  assert.equal(run([signal,flat],[plan])[0].status,"missed");
  assert.equal(run([signal,["100","107","97","101"]],[plan])[0].status,"unknown");
  assert.equal(run([signal,flat,signal],[{...plan,until:2*step}])[0].status,"missed");
  assert.equal(run([["100","107","93","101"]])[0].status,"unknown");
});
test("窗口缺口、错品种、未收盘、重复方案拒绝，未来变化不污染结果",()=>{
  const input=sample([flat,flat]);
  for(const patch of [{symbol:"xyz:CL"},{decision:1},{end:3*step},{history:{...input.history,issues:["timeout"]}}])
    assert.throws(()=>compare({...input,...patch},candidates));
  assert.throws(()=>run([flat],[base,base]));
  assert.throws(()=>run([flat],[candidates[0],candidates[0]]));
  assert.deepEqual(compare({...sample([flat,flat,jump]),end:2*step},candidates),run([flat,flat]));
});
test("入场前失效即结束，不允许后续反弹复活订单",()=>{
  const plan={...base,id:"test",mode:"reclaim",level:"98",confirm:"100"};
  assert.equal(run([drop,flat,jump],[plan])[0].status,"invalidated");
  assert.equal(run([["100","100","97","99"],flat],[plan])[0].status,"unconfirmed");
  const retry={...plan,limit:"98"};
  assert.equal(run([["100","102","97","101"],jump,flat],[retry])[0].status,"invalidated");
});
test("深回踩未触及，收盘突破确认后下一根才入场，未知成本不算净收益",()=>{
  const strong=["100","104","100","103"];
  const r=run([strong,["103","104","102","104"]],[candidates[1],{...candidates[2],cost:null}]);
  assert.equal(r[0].status,"untouched");
  assert.deepEqual([r[1].entryBar,r[1].entry,r[1].netR],[step,"103",null]);
  assert.equal(run([strong])[2].status,"late");
  assert.equal(run([strong,["106","107","100","103"]])[2].status,"invalidated");
});
test("未到期的入场信号与持仓观察结束分开，空头限价方向镜像",()=>{
  const plan={id:"s",mode:"now",limit:"101",direction:"short",target:"95",stop:"105",until:step,cost:"0"};
  const [r]=run([flat,drop],[plan]);
  assert.deepEqual([r.entry,r.status,r.netR,r.mae],["101","wins","1.5",null]);
  assert.equal(run([flat,jump],[{...plan,limit:"102"}])[0].status,"missed");
});
