const assert = require("node:assert/strict");
class Element {
  constructor(tag){this.tag=tag;this.children=[];this.classList={toggle(){}}}
  append(el){this.children.push(el)}
  attachShadow(){return this.shadowRoot=new Element("shadow")}
  set innerHTML(html){this.children=["#count","main","[role=alert]"].map(t=>new Element(t))}
  querySelector(t){return this.children.find(e=>e.tag===t)}
  all(){return [this,...this.children.flatMap(e=>e.all())]}
  setAttribute(){}
}
global.HTMLElement=Element;
global.document={createElement:t=>new Element(t)};
global.window={};
global.customElements={get(){},define(t,cls){global.Card=cls}};
require("../custom_components/riffwaechter/feedback-card.js");
(async()=>{
 const c=new Card(), calls=[];
 c.setConfig({});
 const events=[1,2].map(n=>({id:"rm-"+n,title:"Kalibrierung",reason:"pH",confidence:"Hoch",state:"Offen",t:n,rev:1}));
 const sensor={entity_id:"sensor.review",attributes:{riffwaechter_feedback:1,events}};
 const h={states:{a:sensor},callService:async(...a)=>calls.push(a)};
 c.hass=h;
 const find=t=>c.shadowRoot.all().find(e=>e.tag===t||e.textContent===t);
 const list=find("select");list.value="rm-1";list.onchange();
 await find("Bestätigen").onclick();
 assert.deepEqual(calls[0],["riffwaechter","rueckmeldung",{entity_id:"sensor.review",event:"rm-1",revision:1,action:"yes"}]);
 find("Verlauf").onclick();
 await find("Verwerfen").onclick();
 assert.equal(calls[1][2].action,"no");
 await find("Später (6 h)").onclick();
 assert.equal(calls[2][2].action,"later");
 c.hass={...h,states:{a:sensor,b:sensor}};
 assert(!find("Bestätigen"));
 console.log("OK");
})().catch(err=>{console.error(err);process.exitCode=1});
