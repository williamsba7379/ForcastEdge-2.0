// Research-only injury triage; no score or frozen-card writes.
export function assess(events,scope,cutoff){
 const t=Date.parse(cutoff);
 if(!Number.isFinite(t))throw Error("invalid cutoff");
 const allowed=new Set(["concussion_protocol","injury_dnp","questionable","doubtful","out","cleared","confirmed_starter","conditional_backup","healthy_verified"]);
 const rows=events.filter(e=>e.game===scope.game&&e.team===scope.team&&e.player===scope.player&&e.official===true&&/^https:\/\//.test(e.source)&&allowed.has(e.status)&&Number.isFinite(Date.parse(e.published))&&Date.parse(e.published)<t).sort((a,b)=>Date.parse(a.published)-Date.parse(b.published));
 const relevant=rows.filter(e=>!["conditional_backup","confirmed_starter"].includes(e.status));
 const last=relevant.at(-1);
 const status=!last?"MISSING":last.status==="out"?"INJURED":["cleared","healthy_verified"].includes(last.status)?"HEALTHY_VERIFIED":"UNCERTAIN";
 return {status,review:status!=="HEALTHY_VERIFIED",evidence:rows,bet:"NO BET",points:null};
}
