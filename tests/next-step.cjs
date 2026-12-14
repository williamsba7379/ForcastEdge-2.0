// Exercise the shipped event listeners without a browser or any network access.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const root = path.resolve(__dirname, "..");
const ids = {};
class Element {
  constructor(tag){this.tag=tag; this.events={};this.children=[]; this.dataset={};this.classList={toggle(){}};}
  set id(value){ids[value]=this;}
  setAttribute(){}
  scrollIntoView(){}
  replaceChildren(){this.children=[];}
  append(...items){this.children.push(...items);}
  appendChild(el){this.append(el);}
  querySelector(key){return ids[key]??=new Element(key);}
  addEventListener(name,fn){this.events[name]=fn;}
  click(){if (!this.disabled) this.events.click();}
}
const body = new Element("body"), nav = new Element("nav"), main = new Element("main");
let mode="absent", prints=0, clock=Date.parse("2026-12-16T16:10Z"), tick;
const env={
 document:{body,createElement:tag=>new Element(tag),querySelector:key=>key==="main"?main:nav,
   querySelectorAll:key=>key.startsWith("nav")?nav.children:main.children, addEventListener(){}},
 window:{addEventListener(){},print(){prints++;}}, MutationObserver:class{observe(){}},
 setInterval:fn=>{tick=fn;},Date:class extends Date{static now(){return clock;}},AbortSignal,Intl,
 async fetch(url,options){
   assert.equal(options.cache,"no-store");
   if(url.includes("week-8"))return {ok:true,json:()=>JSON.parse(fs.readFileSync(path.join(root,"data/four-model-head-to-head/2026-week-8.json")))};
   if(mode==="absent")return {ok:false,status:404};
   const games=JSON.parse(fs.readFileSync(path.join(root,"tests/fixtures/recovery-week15.json"))).games;
   for(const g of games) g.models=Object.fromEntries(["A","B","C","C-QB"].map(m=>[m,{winner:g.home,wagerStatus:"NO BET"}]));
   if(mode==="bad")delete games[0].models.B;
   const day=mode==="old"?"2026-12-09":"2026-12-16";
   return {ok:true,json:()=>({games,season:2026,week:15,status:"REVIEW_ONLY_INCOMPLETE",
      sourceGeneratedAt:day+"T15:40Z",archiveSHA256:"a".repeat(64),
      receipt:{day,sha256:"a".repeat(64),published_at:day+"T16:00Z",status:"VERIFIED"}})};
 }};
vm.runInNewContext(fs.readFileSync(path.join(root,"four-model-review.js"),"utf8"),env);
(async()=>{
 const next=ids["fe-next"], hint=next.children[1];
 assert.equal(next.children[0],"Next Step");
 for(mode of ["absent","old","bad","verified"]){
   next.click();
   await new Promise(resolve=>setImmediate(resolve));
   assert.match(hint.textContent,mode==="verified"?/Print report/:/Check again/);
   assert.equal(prints,0);
   console.log("PASS",mode,hint.textContent);
 }
 next.click();assert.equal(prints,1);
 clock+=7*86400000;tick();
 assert.match(hint.textContent,/Check again/);
 assert.equal(ids["#fourModelReviewContent"].children.length,0);
 console.log("PASS print event and Eastern weekly rollover");
})().catch(err=>{console.error(err);process.exitCode=1;});
