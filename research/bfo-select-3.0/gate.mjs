// Research-only publication gate; host must supply authenticated evidence and real clock.
export async function publish({freeze,kickoffs,week,officialVerified,inputVerified,card,clock,archive}){
 const f=Date.parse(freeze), k=kickoffs.map(Date.parse);
 const fail=reason=>({status:"BLOCKED",reason,bet:"NO BET"});
 if(!Number.isFinite(f)||!k.length||k.some(x=>!Number.isFinite(x)))return fail("invalid schedule");
 const expected={16:"2026-12-23T16:00:00Z",17:"2026-12-30T16:00:00Z",18:"2027-01-06T16:00:00Z"};
 if(f!==Date.parse(expected[week]))return fail("wrong freeze");
 const end=Math.min(f+1800000,...k);
 const valid=()=>clock()>=f&&clock()<end;
 if(!valid()||!officialVerified||!inputVerified)return fail("deadline or evidence");
 if(card.research_only!==true||card.wager!=="NO BET"||card.count!==k.length||card.selected_count!==k.length||card.blocked_count!==0)return fail("incomplete research card");
 if(!valid())return fail("deadline");
 try{const r=await archive({slot:"research-week"+week,card,deadline:end});if(!r?.verified||!Number.isFinite(Date.parse(r.sealed))||Date.parse(r.sealed)<f||Date.parse(r.sealed)>=end||!valid())return fail("receipt or deadline");return {status:"RESEARCH_ONLY",receipt:r,bet:"NO BET"};}catch(e){return fail("archive failure");}
}
