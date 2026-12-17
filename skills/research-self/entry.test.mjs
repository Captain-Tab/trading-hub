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
