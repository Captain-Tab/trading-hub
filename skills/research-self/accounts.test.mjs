import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { chmodSync, readFileSync, readdirSync, statSync, symlinkSync } from "node:fs";
import { join } from "node:path";
import { accountKey } from "../../service/lib/trading-data/records.mjs";
import { account, market, local, source, fills } from "./fixture.mjs";
import { listAccounts, readAccount, saveAccount, selectAccount } from "./accounts.mjs";
import { at, change } from "./system.mjs";
import { record } from "./plans.mjs";
import { load } from "./evidence.mjs";
import { query, revisit, saveReview } from "./review.mjs";

const primary={id:"hl-main",name:"主账户",...account,enabled:true};
const secondary={...primary,id:"hl-sub",address:"0x"+"cd".repeat(20)};
const file=(ctx,id)=>join(ctx.root,"study/self/accounts",id+".json");
function host(t) {
  const {root,scope,access}=local(t);
  const {account:unused,...window}=scope;
  return {root,scope:window,access,now:()=>300,grants:["read","save"]};
}
function bind(ctx,id) {
  const selected=selectAccount(ctx,id);
  assert.equal(selected.phase,"preview",selected.reason);
  return {...ctx,...selected.value};
}

test("D1 空清单只读，配置私有且 Git 忽略，模板可跟踪",t=>{
  const ctx=host(t);
  assert.deepEqual(listAccounts(ctx).value,[]);
  assert.deepEqual(readdirSync(ctx.root),[]);
  const stored=saveAccount(ctx,primary);
  assert.equal(stored.phase,"committed");
  assert.equal(statSync(file(ctx,primary.id)).mode & 0o077,0);
  assert.equal(statSync(join(ctx.root,"study/self/accounts")).mode & 0o077,0);
  assert.deepEqual(readdirSync(ctx.root),["study"]);
  const cwd=new URL("../../",import.meta.url);
  const ignored=execFileSync("git",["check-ignore","--no-index","study/self/accounts/hl-main.json",
    "study/self/.env","skills/research-self/templates/account.example.json","skills/research-self/templates/.env.example"],
    {cwd,encoding:"utf8"});
  assert.deepEqual(ignored.trim().split("\n"),["study/self/accounts/hl-main.json","study/self/.env"]);
  const template=JSON.parse(readFileSync(new URL("./templates/account.example.json",import.meta.url)));
  assert.ok(!template.address && !template.enabled);
  const env=readFileSync(new URL("./templates/.env.example",import.meta.url),"utf8");
  assert.ok(env.trim().split("\n").every(line=>/^[A-Z_]+=$/.test(line)));
});

test("D1 交易所和 UID 区分，凭证引用不进入身份，未接入的成交不得请求",async t=>{
  const ctx=host(t);
  const keys=new Set();
  for(const exchange of ["okx","binance"]) {
    for(const uid of ["9007199254740992","9007199254740993"]) {
      const id=exchange+"-"+uid.slice(-1);
      const config={id,name:"主账户",exchange,network:"mainnet",uid,credentialRef:exchange.toUpperCase()+"_MAIN",enabled:true};
      const first=saveAccount(ctx,config);
      assert.equal(first.phase,"committed");
      const selected=bind(ctx,id);
      assert.deepEqual(selected.owner,{exchange,network:"mainnet",uid});
      keys.add(accountKey(selected.owner));
      const r=await load({...selected,grants:["read","save","network"]},{save:true,network:true,sources:[source()]});
      assert.equal(r.phase,"blocked");
      assert.equal(r.reason,"unsupported_exchange");
      assert.deepEqual(r.writes,[]);
      assert.equal(saveAccount(ctx,{...config,credentialRef:exchange.toUpperCase()+"_NEW"},first.ref).phase,"committed");
      assert.deepEqual(bind(ctx,id).owner,selected.owner);
    }
  }
  assert.equal(keys.size,4);
  assert.equal(accountKey(account),"hyperliquid-mainnet-"+account.address);
  assert.deepEqual(readdirSync(ctx.root),["study"]);
  assert.equal(globalThis.fetch.mock.callCount(),0);
});

test("D1 同名账户隔离、按 ID 选择，禁止更换身份或扩大范围",async t=>{
  const ctx=host(t);
  const first=saveAccount(ctx,primary);
  assert.equal(saveAccount(ctx,secondary).phase,"committed");
  const list=listAccounts(ctx).value;
  assert.equal(list.length,2);
  assert.ok(!JSON.stringify(list).includes(account.address));
  assert.equal(selectAccount(ctx,"主账户").phase,"blocked");
  const main=bind(ctx,primary.id);
  assert.equal(selectAccount(main,secondary.id).phase,"blocked");
  assert.equal(saveAccount(ctx,{...primary,address:secondary.address},first.ref).phase,"blocked");
  const a=await load(main,{save:true,sources:[source()]});
  const sub=bind(ctx,secondary.id);
  assert.equal((await load(sub)).value.result.fills,0);
  const b=await load(sub,{save:true,sources:[source()]});
  assert.notEqual(a.writes[0].ref,b.writes[0].ref);
  assert.equal(query(main,b.value).phase,"blocked");
  assert.equal((await load({...main,grants:[]})).phase,"blocked");
  assert.equal((await load({...main,grants:["read"]},{save:true})).phase,"blocked");
});

test("D1 计划到复盘跨进程重开，改名保持绑定，停用、撤权后拒绝旧选择",async t=>{
  const ctx=host(t);
  const created=saveAccount(ctx,primary);
  const main=bind(ctx,primary.id);
  const plan={id:"P",reason:"构造计划",operationId:"p",data:{account:main.owner,market,direction:"long",thesis:"突破"}};
  assert.equal(record({...main,now:()=>1},plan).phase,"committed");
  const v=await load(main,{sources:[source()],save:true});
  const assessment={judgment:"待验证",plan:"无预算",execution:"无纪律",result:"净额 98 USDC"};
  const saved=saveReview(main,v.value,{id:"R",reason:"构造",operationId:"r",body:"复盘",
    selections:[{planId:"P",decisions:{1:{time:9},2:{time:19}},assessment}]});
  assert.equal(saved.phase,"committed");
  const updated={...primary,name:"短线账户"};
  const renamed=saveAccount(ctx,updated,created.ref);
  assert.equal(renamed.phase,"committed");
  assert.equal(saveAccount(ctx,primary,created.ref).phase,"blocked");
  const code=`import {selectAccount} from "./accounts.mjs";
    import {load} from "./evidence.mjs";
    import {query,revisit} from "./review.mjs";
    const host={...JSON.parse(process.argv[1]),access:()=>true};
    const ctx={...host,...selectAccount(host,"hl-main").value};
    const {value}=await load(ctx);
    const {hits}=query(ctx,value,{planId:"P"}).value;
    const r=await revisit(ctx,hits[0].ref.id,hits[0].ref);
    console.log(JSON.stringify([hits.length,hits[0].ref,r.value.original.result.refs]));`;
  const result=execFileSync(process.execPath,["--input-type=module","-e",code,JSON.stringify(ctx)],{
    cwd:new URL(".",import.meta.url),env:{NODE_NO_WARNINGS:"1"},encoding:"utf8"});
  assert.deepEqual(JSON.parse(result),[1,saved.ref,v.value.result.refs]);
  const denied={...main,access:kind=>kind!=="accounts"};
  assert.equal((await load(denied)).phase,"blocked");
  assert.deepEqual(listAccounts(denied).value,[]);
  const disabled=saveAccount(ctx,{...updated,enabled:false},renamed.ref);
  assert.equal(disabled.phase,"committed");
  assert.equal(selectAccount(ctx,primary.id).phase,"blocked");
  assert.equal((await load(main)).phase,"blocked");
  assert.equal(record(main,{...plan,id:"other"}).phase,"blocked");
  assert.equal(query(main,v.value).phase,"blocked");
  assert.equal((await revisit(main,"R")).phase,"blocked");
  assert.equal(saveAccount(ctx,updated,disabled.ref).phase,"committed");
  assert.equal((await revisit(bind(ctx,primary.id),"R")).value.original.result.window.net,"98");
});

test("D1 拒绝越界、混合身份、明文凭证字段、无权写入与异常路径",t=>{
  const ctx=host(t);
  for (const patch of [{id:"../x"},{id:"HL"},{address:"bad"},{apiKey:"dummy"},{secret:"dummy"},
    {uid:"99"},{credentialRef:"OKX_MAIN"},{network:"wrong"},{enabled:"false"},{exchange:"okx",uid:99}]) {
    assert.equal(saveAccount(ctx,{...primary,...patch}).phase,"blocked");
  }
  assert.equal(saveAccount({...ctx,access:()=>false},primary).phase,"blocked");
  assert.deepEqual(readdirSync(ctx.root),[]);
  saveAccount(ctx,primary);
  symlinkSync(file(ctx,primary.id),file(ctx,secondary.id));
  assert.equal(readAccount(ctx,secondary.id).phase,"blocked");
  assert.equal(saveAccount(ctx,secondary).phase,"blocked");
  chmodSync(file(ctx,primary.id),0o644);
  assert.equal(selectAccount(ctx,primary.id).phase,"blocked");
  assert.ok(listAccounts(ctx).gaps.length);
});

test("D1 账户级纪律按 UID 隔离，拒绝缺失身份和已停用选择",t=>{
  const ctx=host(t);
  const config={id:"okx-main",name:"主账户",exchange:"okx",network:"mainnet",uid:"103",enabled:true};
  const first=saveAccount(ctx,config);
  const main=bind(ctx,config.id);
  const other={...main.owner,uid:"104"};
  const rule={id:"R",operationId:"r",reason:"确认",data:{title:"纪律",status:"active",account:main.owner}};
  assert.equal(change(ctx,"rules",{...rule,data:{...rule.data,account:{exchange:"okx",network:"mainnet"}}}).phase,"blocked");
  assert.equal(change(main,"rules",rule).phase,"committed");
  assert.equal(at(ctx,{account:main.owner}).value.length,1);
  assert.equal(at(ctx,{account:other}).value.length,0);
  assert.equal(saveAccount(ctx,{...config,enabled:false},first.ref).phase,"committed");
  assert.equal(change(main,"rules",{...rule,id:"R2"}).phase,"blocked");
});

test("D1 同一身份不能用新 ID 重登，停用不释放身份，不同环境独立",t=>{
  const ctx=host(t);
  const first=saveAccount(ctx,primary);
  assert.equal(first.phase,"committed");
  const alias={...primary,id:"alias",address:"0x"+"AB".repeat(20)};
  const limited={...ctx,access:(_,id)=>id==="alias"};
  assert.deepEqual(saveAccount(limited,alias),{phase:"blocked",reason:"conflict"});
  assert.equal(saveAccount(ctx,{...primary,enabled:false},first.ref).phase,"committed");
  assert.equal(saveAccount(limited,alias).phase,"blocked");
  assert.equal(selectAccount(limited,"alias").phase,"blocked");
  assert.equal(saveAccount(limited,{...alias,network:"testnet"}).phase,"committed");
  assert.deepEqual(listAccounts(limited).value.map(a=>a.id),["alias"]);
});

test("D1 停用再恢复不复用旧版本，相同内容重试不生成新版本",t=>{
  const ctx=host(t);
  const first=saveAccount(ctx,primary);
  const disabled=saveAccount(ctx,{...primary,enabled:false},first.ref);
  const restored=saveAccount(ctx,primary,disabled.ref);
  assert.equal(restored.phase,"committed");
  assert.deepEqual(saveAccount(ctx,primary,disabled.ref),restored);
  const renamed={...primary,name:"改名"};
  assert.equal(saveAccount(ctx,renamed,first.ref).phase,"blocked");
  assert.equal(saveAccount(ctx,renamed,{...restored.ref,revision:first.ref.revision}).reason,"conflict");
  assert.equal(readAccount(ctx,primary.id).value.data.name,primary.name);
  assert.equal(saveAccount(ctx,renamed,restored.ref).phase,"committed");
});

test("D1 列表不经固定 ID 或显示名泄露地址和 UID",t=>{
  const ctx=host(t);
  const okx={id:"okx-main",exchange:"okx",network:"mainnet",uid:"12345678",name:"主账户",enabled:true};
  for (const config of [primary,okx]) {
    const key=config.address ?? config.uid;
    for (const patch of [{id:key},{id:"main-"+key},{name:"主账户 "+key.toUpperCase()}]) {
      assert.equal(saveAccount(ctx,{...config,...patch}).phase,"blocked");
    }
    assert.equal(saveAccount(ctx,config).phase,"committed");
    assert.ok(!JSON.stringify(listAccounts(ctx).value).includes(key));
  }
});

test("D1 账户纪律查询在跨户、撤权或停用时拒绝旧选择",t=>{
  const ctx=host(t);
  const first=saveAccount(ctx,primary);
  const main=bind(ctx,primary.id);
  const rule={id:"R",operationId:"r",reason:"确认",data:{title:"纪律",status:"active",account}};
  assert.equal(change(main,"rules",rule).phase,"committed");
  assert.equal(at(main,{account}).value.length,1);
  assert.equal(at(main,{account:secondary}).phase,"blocked");
  assert.equal(at({...main,access:kind=>kind!=="accounts"},{account}).phase,"blocked");
  assert.equal(saveAccount(ctx,{...primary,enabled:false},first.ref).phase,"committed");
  assert.equal(at(main,{account}).phase,"blocked");
  assert.deepEqual(at(ctx,{}).value,[]);
});

test("D1 取数中停用或撤权停止后续请求和入库，不返回成交",async t=>{
  for(const mode of ["停用","撤权","正常"]) {
    const ctx=host(t);
    const first=saveAccount(ctx,primary);
    let active=true;
    const calls=[];
    const main={...bind(ctx,primary.id),now:()=>110,grants:["read","save","network"],
      scope:{...ctx.scope,account,markets:"allPerps"},network:{fills:"recent",funding:"history"},
      access:kind=>kind!=="accounts" || active,
      fetchText:async body=>{
        calls.push(body.type);
        if (body.type!=="userFills") return "[]";
        if (mode==="停用") assert.equal(saveAccount(ctx,{...primary,enabled:false},first.ref).phase,"committed");
        if (mode==="撤权") active=false;
        return JSON.stringify(fills);
      }};
    const result=await load(main,{save:true,network:true});
    if (mode==="正常") {
      assert.equal(result.phase,"committed");
      assert.equal(result.value.result.fills,2);
      assert.equal(calls.length,2);
    } else {
      assert.equal(result.phase,"blocked");
      assert.equal(result.value,undefined);
      assert.deepEqual(result.writes,[]);
      assert.deepEqual(calls,["userFills"]);
      assert.deepEqual(readdirSync(ctx.root),["study"]);
    }
  }
});

test("D1 改名保持选择，取数中停用再恢复必须重选",async t=>{
  const ctx=host(t);
  const first=saveAccount(ctx,primary);
  const renamed={...primary,name:"日内"};
  const bound=bind(ctx,primary.id);
  const current=saveAccount(ctx,renamed,first.ref);
  assert.equal((await load(bound)).phase,"preview");
  const main={...bound,now:()=>110,scope:{...bound.scope,markets:"allPerps"},
    grants:["read","save","network"],network:{fills:"recent"},fetchText:async()=>{
      const disabled=saveAccount(ctx,{...renamed,enabled:false},current.ref);
      assert.equal(saveAccount(ctx,renamed,disabled.ref).phase,"committed");
      return JSON.stringify(fills);
    }};
  const result=await load(main,{save:true,network:true});
  assert.equal(result.phase,"blocked");
  assert.deepEqual(result.writes,[]);
  assert.equal(at(bound,{account}).phase,"blocked");
  assert.equal((await load(bound)).phase,"blocked");
  const fresh=await load(bind(ctx,primary.id));
  assert.equal(fresh.value.result.fills,0);
});

for (const revoked of ["network","read","save","scope"]) {
  test("D1 响应前撤销 "+revoked+" 停止采集并保留先前回执",async t=>{
    const ctx=host(t);
    saveAccount(ctx,primary);
    const calls=[];
    const bound=bind(ctx,primary.id);
    const main={...bound,now:()=>110,scope:{...bound.scope,markets:"allPerps",kinds:["fills","funding","positions"]},
      grants:["read","save","network"],network:{fills:"recent",funding:"history",positions:"snapshot"},
      fetchText:async body=>{
        calls.push(body.type);
        if (body.type==="userFills") return JSON.stringify(fills);
        if (revoked==="scope") main.scope={...main.scope,T:50};
        else main.grants=main.grants.filter(grant=>grant!==revoked);
        return "[]";
      }};
    const result=await load(main,{save:true,network:true});
    assert.deepEqual(calls,["userFills","userFunding"]);
    assert.equal(result.phase,"blocked");
    assert.equal(result.reason,"restricted");
    assert.equal(result.value,undefined);
    assert.deepEqual(result.writes.map(w=>w.phase),["committed"]);
    const localView=await load({...bound,scope:{...bound.scope,markets:"allPerps"}});
    assert.deepEqual(localView.value.result.refs,[result.writes[0].ref]);
  });
}
