import test from "node:test";
import assert from "node:assert/strict";
import {readInfoOnce} from "./index.mjs";

test("09 慢响应体与排队均受截止约束，超时后释放槽位",async t=>{
  const query={type:"l2Book",coin:"BTC"};
  const send=t.mock.method(globalThis,"fetch",async (_, {signal})=>({
    ok:true,text:()=>new Promise((resolve,reject)=>{
      const timer=setTimeout(()=>resolve("late"),600);
      signal.addEventListener("abort",()=>{clearTimeout(timer);reject(signal.reason);},{once:true});
    })
  }));
  const slots=Array.from({length:4},()=>readInfoOnce(query,Date.now()+350).catch(e=>e.name));
  const start=Date.now();
  await assert.rejects(readInfoOnce(query,start+30),/deadline/);
  assert.ok(Date.now()-start<250);
  assert.deepEqual(await Promise.all(slots),Array(4).fill("AbortError"));
  assert.equal(send.mock.callCount(),4);
  send.mock.mockImplementation(async()=>({ok:true,text:async()=>"ok"}));
  assert.equal(await readInfoOnce(query,Date.now()+1000),"ok");
});
