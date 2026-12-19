// @ts-nocheck
// HSW365 iRUN enterprise desk. Uses the existing signed owner PIN session.
// No outbound communications, calendar bookings, charges or paid AI calls.
const base = Deno.env.get("SUPABASE_URL");
const key = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
const cors = {"Access-Control-Allow-Origin":"*","Access-Control-Allow-Headers":"content-type, x-hsw-owner, authorization, apikey","Access-Control-Allow-Methods":"POST, OPTIONS","Cache-Control":"no-store"};
const reply = (data, status=200) => new Response(JSON.stringify(data), {status,headers:{...cors,"Content-Type":"application/json"}});
const products = ["QUEENEE","CALLTWIN","ESTIMATES365","SECURED365","Custom AI","Enterprise bundle"];
const stages = ["research","qualified","meeting","proposal","won","lost"];
const emailOK = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
const cut = (v,n=2000) => typeof v==="string" ? v.trim().slice(0,n) : "";
const amount = v => typeof v==="number" && Number.isFinite(v) && v>=0 && v<=9999999999 ? Math.round(v*100)/100 : null;
async function owner(req,b) {
  const token = req.headers.get("x-hsw-owner") || b.owner_token;
  if (typeof token!=="string" || !token || token.length>512) return false;
  try {
    const r=await fetch(base+"/functions/v1/owner-pin",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({a:"verify",token}),signal:AbortSignal.timeout(8000)});
    return r.ok && (await r.json()).ok===true;
  } catch { return false; }
}
async function db(table, query={}, options={}) {
  const url=base+"/rest/v1/"+table+"?"+new URLSearchParams(query);
  const r=await fetch(url,{...options,headers:{apikey:key,Authorization:"Bearer "+key,"Content-Type":"application/json",...(options.headers||{})},signal:AbortSignal.timeout(12000)});
  if(!r.ok) throw new Error("Database request failed");
  return r.status===204 ? [] : await r.json();
}
const leadFields="email,business,contact,trade,website,city,state,status,product,why_now,created_at";
function validate(b) {
  const d={email:cut(b.email,320).toLowerCase(), product:cut(b.product,40), stage:cut(b.stage,20),
    need:cut(b.need),authority:cut(b.authority),budget:cut(b.budget),timing:cut(b.timing),
    scope:cut(b.scope,4000), next_action:cut(b.next_action),next_due:b.next_due||null,
    meeting_at:b.meeting_at||null,meeting_confirmed:b.meeting_confirmed===true,
    proposed_value:amount(b.proposed_value),collected_value:amount(b.collected_value),contract_ref:cut(b.contract_ref,300)};
  const fail=m=>({error:m});
  if(!emailOK.test(d.email)||!products.includes(d.product)||!stages.includes(d.stage)) return fail("Choose a valid existing lead, product and stage.");
  if(d.proposed_value===null||d.collected_value===null||d.collected_value>d.proposed_value) return fail("Enter valid amounts; collected cannot exceed proposed.");
  if(d.next_due && (!/^\d{4}-\d{2}-\d{2}$/.test(d.next_due)||!Number.isFinite(Date.parse(d.next_due)))) return fail("Invalid next-action date.");
  if(d.meeting_at && !Number.isFinite(Date.parse(d.meeting_at))) return fail("Invalid meeting date.");
  if(!["research","lost"].includes(d.stage) && ![d.need,d.authority,d.budget,d.timing].every(Boolean)) return fail("Record confirmed need, authority, budget and timing before qualifying.");
  if(d.stage==="meeting" && (!d.meeting_confirmed||!d.meeting_at)) return fail("Record the confirmed appointment and time.");
  if(["proposal","won"].includes(d.stage) && (!d.scope||d.proposed_value<=0)) return fail("Enter scope and a proposed value.");
  if(d.stage==="won"&&!d.contract_ref) return fail("Record the signed agreement reference first.");
  if(d.stage!=="won"&&d.collected_value>0) return fail("Record collected revenue only after the deal is won.");
  return {d};
}
Deno.serve(async req=>{
  if(req.method==="OPTIONS") return new Response(null,{status:204,headers:cors});
  if(req.method!=="POST") return reply({error:"POST required."},405);
  let b;try{b=await req.json();if(!b||typeof b!=="object"||Array.isArray(b))throw Error();}catch{return reply({error:"Invalid request."},400);}
  if(!await owner(req,b)) return reply({error:"Owner PIN sign-in required."},401);
  try {
    if(b.a==="list"){
      const [deals,leads]=await Promise.all([
        db("irun_enterprise_deals",{select:"*",order:"updated_at.desc",limit:"500"}),
        db("irun_sales_leads",{select:leadFields,status:"not.in.(unsubscribed,bounced,skipped)",order:"created_at.desc",limit:"250"})
      ]);
      const q=cut(b.q,100).replace(/[%_*(),]/g,"");
      let candidates=leads;
      if(q) candidates=await db("irun_sales_leads",{select:leadFields,business:"ilike.*"+q+"*",status:"not.in.(unsubscribed,bounced,skipped)",limit:"100"});
      const sup=await db("irun_suppress",{select:"email",limit:"20000"});
      const suppressed=new Set(sup.map(r=>r.email));
      const existing=new Set(deals.map(r=>r.email));
      const dealLeads=await Promise.all(deals.slice(0,500).reduce((a,r,i)=>{if(i%50===0)a.push([]);a[a.length-1].push(r.email);return a;},[]).map(emails=>db("irun_sales_leads",{select:leadFields,email:"in.("+emails.map(e=>'"'+e.replace(/["\\]/g,"")+'"').join(",")+")"})));
      return reply({deals,leads:candidates.filter(r=>!suppressed.has(r.email)&&!existing.has(r.email)),dealLeads:dealLeads.flat(),truncated:deals.length===500});
    }
    if(b.a==="save"){
      const v=validate(b.deal||{});if(v.error)return reply(v,400);
      const d=v.d;
      const [lead,previous,suppress]=await Promise.all([
        db("irun_sales_leads",{select:"email,status",email:"eq."+d.email,limit:"1"}),
        db("irun_enterprise_deals",{select:"email",email:"eq."+d.email,limit:"1"}),
        db("irun_suppress",{select:"email",email:"eq."+d.email,limit:"1"})
      ]);
      if(!lead.length)return reply({error:"Lead not found in the existing sales pipeline."},404);
      if(!previous.length&&(suppress.length||["unsubscribed","bounced","skipped"].includes(lead[0].status)))return reply({error:"Lead is suppressed or skipped."},409);
      const rows=await db("irun_enterprise_deals",{on_conflict:"email"},{method:"POST",headers:{Prefer:"resolution=merge-duplicates,return=representation"},body:JSON.stringify({...d,updated_at:new Date().toISOString()})});
      return reply({deal:rows[0]});
    }
    return reply({error:"Unknown action."},400);
  }catch{return reply({error:"Enterprise desk unavailable. Please retry."},503);}
});
