const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
let handler, auth=false,suppressed=false, calls=[];
const sample={email:"sample@company.test",business:"Test-only fixture",status:"draft",product:"calltwin"};
const ctx={Deno:{env:{get:k=>k==="SUPABASE_URL"?"https://fixture.invalid":"test-key"},serve:f=>handler=f},Response,Request,URLSearchParams,AbortSignal,Date,Math,Set,fetch:async(url,opt)=>{
  calls.push(String(url));
  if(String(url).includes("owner-pin"))return Response.json({ok:auth});
  if(String(url).includes("irun_suppress"))return Response.json(suppressed?[{email:sample.email}]:[]);
  if(String(url).includes("irun_enterprise_deals")&&opt?.method==="POST")return Response.json([JSON.parse(opt.body)]);
  if(String(url).includes("irun_enterprise_deals"))return Response.json([]);
  if(String(url).includes("irun_sales_leads"))return Response.json([sample]);
  throw Error("Unexpected request");
}};
vm.runInNewContext(fs.readFileSync('supabase/functions/irun-enterprise/index.ts','utf8'),ctx);
async function req(body){let res=await handler(new Request("https://fixture.invalid",{method:"POST",headers:{"x-hsw-owner":"fixture-token"},body:JSON.stringify(body)}));return [res.status,await res.json()];}
(async()=>{
assert.equal((await req({a:"list"}))[0],401); assert.equal(calls.filter(x=>x.includes("rest/v1")).length,0);
auth=true;
let [s,r]=await req({a:"list"});assert.equal(s,200);assert.equal(r.leads.length,1);
const base={email:sample.email,product:"CALLTWIN",stage:"research",proposed_value:0,collected_value:0};
assert.equal((await req({a:"save",deal:{...base,stage:"qualified"}}))[0],400);
assert.equal((await req({a:"save",deal:{...base,collected_value:50}}))[0],400);
assert.equal((await req({a:"save",deal:{...base,stage:"meeting",need:"n",authority:"a",budget:"b",timing:"t"}}))[0],400);
assert.equal((await req({a:"save",deal:{...base,stage:"won",need:"n",authority:"a",budget:"b",timing:"t",scope:"s",proposed_value:500}}))[0],400);
assert.equal((await req({a:"save",deal:base}))[0],200);
suppressed=true;assert.equal((await req({a:"save",deal:base}))[0],409);
assert.equal((await req({a:"list"}))[1].leads.length,0);
console.log("9 tests passed: owner gate, list, qualification, meeting, revenue, signed contract, save and suppression.");
})().catch(e=>{console.error(e);process.exit(1)});
