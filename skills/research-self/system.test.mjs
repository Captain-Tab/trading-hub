import {test} from "node:test";
import assert from "node:assert/strict";
import {readdirSync} from "node:fs";
import {local,market,account} from "./fixture.mjs";
import {at, change, conflicts} from "./system.mjs";
import {publish,read} from "./archive.mjs";

test("S01 个人体系为空，不建目录不查交易",t=>{
  const ctx = local(t);
  assert.deepEqual(at(ctx,{}).value,[]);
  assert.deepEqual(readdirSync(ctx.root),[]);
});

test("S02 外部候选只有本人确认后生效，策略范围独立",t=>{
  const ctx = local(t);
  const data = {title:"仓位管理",source:"外部案例",counter:"行情反转",status:"candidate",limit:"2",market};
  const input = {id:"R1",operationId:"one",reason:"候选",data};
  const a = change({...ctx, now:()=>90},"rules",input);
  const b = {...input,operationId:"two",previous:a.ref,data:{...data,status:"active"}};
  assert.equal(change({...ctx,access:(_,id,mode)=>mode!=="confirm"},"rules",b).phase,"blocked");
  assert.equal(change({...ctx,now:()=>100},"rules",b).phase,"committed");
  assert.equal(at(ctx,{market,time:95}).value.length,0);
  assert.equal(at(ctx,{market,time:101}).value[0].ref.revision,2);
  assert.equal(at(ctx,{market,time:100}).gaps[0],"time_uncertain");
  const strategy = {id:"S1",operationId:"s1",reason:"本人",data:{title:"策略",status:"active",account}};
  const saved = change(ctx,"strategies",strategy);
  assert.equal(saved.phase,"committed");
  const revised = {...strategy,operationId:"s2",previous:saved.ref,data:{...strategy.data,title:"新策略"}};
  assert.equal(change({...ctx,now:()=>301},"strategies",revised).ref.revision,2);
  assert.equal(at(ctx,{account,time:302},"strategies").value[0].data.title,"新策略");
  assert.equal(at(ctx,{account:{...account,network:"testnet"}},"strategies").value.length,0);
});

test("S03 生效、暂停、恢复、废止各按当时状态",t=>{
  const ctx = local(t);
  let previous=null;
  for (const [i,status] of ["active","paused","active","retired"].entries()) {
    const entry = change({...ctx,now:()=>90+10*i},"rules",{
      id:"R1",previous,operationId:"op"+i,reason:status,data:{title:"仓位上限",status,market,limit:"2"},
    });
    previous = entry.ref;
  }
  assert.deepEqual([95,105,115,125].map(time=>at(ctx,{time}).value.length),[1,0,1,0]);
  assert.equal(change(ctx,"rules",{id:"R1",operationId:"again",previous,reason:"恢复",
    data:{title:"失效",status:"active"}}).phase,"blocked");
});

test("S04 同触发条件互斥，不任意决定优先级",t=>{
  const ctx=local(t);
  for(const instruction of ["require","forbid"]) {
    change(ctx,"rules",{id:instruction,operationId:"a",reason:"本人",data:{
      status:"active",title:instruction,trigger:"上破",action:"increase",instruction}});
  }
  const rules=at(ctx,{}).value;
  assert.equal(conflicts(rules,"increase","上破").size,2);
  assert.equal(conflicts(rules,"increase","其他").size,0);
});

for (const kind of ["rules","strategies"]) {
  test("S03 "+kind+" 底层发布不能恢复废止项",t=>{
    const ctx=local(t);
    const input={id:"R",operationId:"a",reason:"确认",data:{title:"仓位管理",status:"active"}};
    const first=change(ctx,kind,input);
    const retired={...input,operationId:"b",previous:first.ref,data:{...input.data,status:"retired"}};
    const saved=publish(ctx,kind,retired);
    assert.equal(saved.phase,"committed");
    assert.deepEqual(publish(ctx,kind,retired),saved);
    const next={...input,operationId:"c",previous:saved.ref};
    assert.equal(change(ctx,kind,next).reason,"invalid_transition");
    assert.equal(publish(ctx,kind,next,()=>{}).reason,"invalid_transition");
    assert.deepEqual(read(ctx,kind,"R").value.ref,saved.ref);
    assert.deepEqual(at(ctx,{time:301},kind).value,[]);
  });

  test("S03 "+kind+" 底层发布不能倒签生效时间",t=>{
    const ctx=local(t);
    const input={id:"R",operationId:"a",reason:"确认",data:{title:"仓位管理",status:"active",effectiveAt:299}};
    assert.equal(change(ctx,kind,input).reason,"invalid_effective_time");
    assert.equal(publish(ctx,kind,input).reason,"invalid_effective_time");
    const scheduled={...input,data:{...input.data,effectiveAt:310}};
    assert.equal(publish(ctx,kind,scheduled).phase,"committed");
    assert.equal(at(ctx,{time:309},kind).value.length,0);
    assert.equal(at(ctx,{time:311},kind).value.length,1);
  });
}
