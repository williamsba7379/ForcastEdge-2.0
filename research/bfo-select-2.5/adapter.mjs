// Research-only adapter. External verifier and write-once archive are mandatory.
import {select} from "../bfo-select-2.4/select.mjs";
export function freezeForDate(date){
 if(!/^\d{4}-\d{2}-\d{2}$/.test(date))throw Error("date");
 const d=new Date(date+"T00:00:00Z");
 if(d.toISOString().slice(0,10)!==date||d.getUTCDay()!==3)throw Error("Wednesday required");
 for(const h of [15,16]){
 const t=new Date(date+"T"+h+":00:00Z");
 if(new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",hour:"2-digit",hourCycle:"h23"}).format(t)==="11")return t.toISOString();
 }throw Error("freeze");
}
export async function run({date,week,slate,rows,now,officialComplete,verify,archive}){
 const fail=reason=>({status:"BLOCKED",reason,bet:"NO BET"});
 try{
 if(!officialComplete)return fail("official priority");
 const freeze=freezeForDate(date),f=Date.parse(freeze),n=Date.parse(now);
 if(!Number.isFinite(n)||n<f||n>=f+1800000)return fail("execution window");
 if(!Array.isArray(slate)||!slate.length||!Array.isArray(rows)||typeof verify!=="function"||typeof archive!=="function")return fail("missing upstream");
 if(!await verify("slate",{date,week,slate}))return fail("unverified slate");
 const ids=new Set(slate.map(g=>g.game_id));
 if(ids.size!==slate.length||rows.length!==ids.size||new Set(rows.map(r=>r.game_id)).size!==ids.size)return fail("coverage");
 const picks=[];
 for(const g of slate){
 const r=rows.find(r=>r.game_id===g.game_id);
 if(!r||!g.game_id||r.home!==g.home||r.away!==g.away||r.kickoff!==g.kickoff||+r.week!==week||Date.parse(r.wednesday_freeze)!==f||!Number.isFinite(Date.parse(g.kickoff))||Date.parse(g.kickoff)<=n)return fail("scope or early kickoff");
 if(!await verify("prediction",{row:r,game:g,freeze}))return fail("unverified upstream evidence");
 const o=select(r);if(o.status!=="RESEARCH_ONLY")return fail(o.reason);
 picks.push({game_id:g.game_id,b:r.b_pick,b_fo:r.b_fo_pick,select:o.winner,override:o.override});
 }
 const card={status:"RESEARCH_ONLY",date,week,freeze,executedAt:now,picks,bet:"NO BET"};
 const receipt=await archive("bfo25-"+date,JSON.stringify(card));
 if(!receipt||receipt.verified!==true)return fail("archive not verified");
 return {...card,receipt};
 }catch(e){return fail("upstream or archive failure: "+String(e));}
}
