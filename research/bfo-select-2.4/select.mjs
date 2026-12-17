// Research only; NO BET. Frozen rule from Research 2.3.
export const SOURCE="b6e1ee626f87592f1bdfe16a206cd64117513f18";
export function select(r) {
 const blocked=reason=>({status:"BLOCKED",winner:null,reason});
 if(!r.b_pick||!r.b_fo_pick||!r.home||!r.away||r.home===r.away||![r.home,r.away].includes(r.b_pick)||![r.home,r.away].includes(r.b_fo_pick)) return blocked("invalid teams");
 const freeze=Date.parse(r.wednesday_freeze),kick=Date.parse(r.kickoff);
 if(!Number.isFinite(freeze)||!Number.isFinite(kick)||freeze>=kick) return blocked("invalid freeze");
 const parts=new Intl.DateTimeFormat("en-US",{timeZone:"America/New_York",weekday:"short",hour:"2-digit",minute:"2-digit",second:"2-digit",hourCycle:"h23"}).formatToParts(new Date(freeze));
 const p=Object.fromEntries(parts.map(x=>[x.type,x.value]));
 if(p.weekday!=="Wed"||p.hour!=="11"||p.minute!=="00"||p.second!=="00"||freeze%1000!==0) return blocked("not Wednesday 11 ET");
 for(const k of ["history_evidence_ts","weather_evidence_ts","injury_evidence_ts"]){
 if(k==="injury_evidence_ts"&&!r[k])continue;
 const t=Date.parse(r[k]);if(!Number.isFinite(t)||t>=freeze)return blocked("missing or late "+k);
 }
 if(r.all_evidence_before_freeze!=="true")return blocked("unverified evidence");
 const keys=["b_margin","b_fo_margin","matchup","rest"];
 if(keys.some(k=>r[k]===undefined||r[k]===null||String(r[k]).trim()===""||!Number.isFinite(Number(r[k]))))return blocked("missing margin or factor");
 const [b,fo,m,rest]=keys.map(k=>Number(r[k]));
 if(!b||!fo||(b>0?r.home:r.away)!==r.b_pick||(fo>0?r.home:r.away)!==r.b_fo_pick)return blocked("inconsistent margin");
 const states=String(r.factor_states||"").split("|");
 if(states.length!==13||![4,5].every((i)=>states[i]===(Number(r[i===4?"rest":"matchup"])===0?"VZ":"NZ")))return blocked("unverified matchup or rest");
 const d=Math.sign(fo);
 const use=r.b_pick!==r.b_fo_pick&&Math.abs(m)>=1.5&&Math.sign(m)===d&&(rest===0||Math.sign(rest)===d);
 return {status:"RESEARCH_ONLY",winner:use?r.b_fo_pick:r.b_pick,override:use,bet:"NO BET"};
}
