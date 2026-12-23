import {test} from "node:test";
import assert from "node:assert/strict";
import {readdirSync} from "node:fs";
import {local,market,account} from "./fixture.mjs";
import {at, change, checkTrade, conflicts} from "./system.mjs";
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


test("07 23 24 25 生效纪律、数量上限、覆盖不足与未知触发",t=>{
  const ctx={...local(t),ruleCoverage:"full",now:()=>1};
  const target={account,market,time:10,asOf:20,action:"add",after:"11"};
  assert.equal(checkTrade({...ctx,ruleCoverage:null},target).phase,"blocked");
  assert.deepEqual(checkTrade({...ctx,ruleCoverage:"partial"},target).gaps,["partial"]);
  assert.deepEqual(checkTrade(ctx,target).value,[]);
  for (const [id,rule] of Object.entries({cap:{limit:"10"},loss:{instruction:"forbid",trigger:"loss"},
      idea:{nature:"hypothesis",limit:"1"}})) {
    const data={market,title:id,status:"active",action:"add",...rule};
    assert.equal(change(ctx,"rules",{id,operationId:id,reason:id,data}).phase,"committed");
  }
  const result=checkTrade(ctx,target).value;
  assert.equal(result.length,2);
  assert.equal(result.find(c=>c.ref.id==="loss").result,"证据不足");
  assert.ok(checkTrade(ctx,{...target,trigger:"loss"}).value.every(c=>c.result==="按当前纪律不可执行"));
  assert.ok(checkTrade(ctx,{...target,time:1}).gaps.includes("time_uncertain"));
});

test("07 带数量限制的禁止规则在限内与越限时遵循复盘口径",t=>{
  const ctx={...local(t),ruleCoverage:"full",now:()=>1};
  const data={title:"加仓上限",market,status:"active",action:"add",instruction:"forbid",limit:"10"};
  assert.equal(change(ctx,"rules",{id:"cap",operationId:"one",reason:"上限",data}).phase,"committed");
  const check=after=>checkTrade(ctx,{account,market,time:10,asOf:11,action:"add",after}).value[0].result;
  assert.equal(check("9"),"未超数量上限");
  assert.equal(check("10"),"未超数量上限");
  assert.equal(check("11"),"按当前纪律不可执行");
  assert.equal(check(undefined),"证据不足");
});

test("本人决策只临时展示已适用的语义纪律，不代判或复制到计划核对项",t=>{
  const ctx={...local(t),ruleCoverage:"full",now:()=>1};
  const target={account,time:10,asOf:11,action:"open"};
  for (const [id,rule] of Object.entries({
    entry:{action:"open"},risk:{},evidence:{},pending:{status:"candidate"},
    other:{action:"close"},uncertain:{trigger:"事件"},ban:{action:"open",instruction:"forbid"}
  })) {
    assert.equal(change(ctx,"rules",{id,operationId:id,reason:"确认",body:"核对"+id,
      data:{account,title:id,status:"active",...rule}}).phase,"committed");
  }
  const result=checkTrade(ctx,target);
  assert.deepEqual(result.manual.map(item=>item.body).sort(),["核对entry","核对evidence","核对risk"]);
  for (const item of result.manual) {
    assert.deepEqual(result.value.find(c=>c.ref.id===item.ref.id),{ref:item.ref,result:"证据不足"});
  }
  assert.equal(result.value.find(c=>c.ref.id==="ban").result,"按当前纪律不可执行");
  assert.deepEqual(checkTrade(ctx,{...target,time:1}).manual,[]);
  assert.equal(checkTrade({...ctx,ruleCoverage:null},target).manual,undefined);
  assert.deepEqual(checkTrade(ctx,{...target,action:"reduce"}).manual.map(c=>c.ref.id).sort(),["evidence","risk"]);
});
