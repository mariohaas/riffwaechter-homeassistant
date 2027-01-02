class RiffFeedback extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({mode:"open"});
  }
  setConfig(config) { this.config=config; this.last=null; this.render(); }
  static getStubConfig() { return {}; }
  getCardSize() { return this.count ? 6 : 2; }
  set hass(hass) {
    this.h=hass;
    const matches=Object.values(hass.states).filter(s=>s.attributes.riffwaechter_feedback===1 &&
      (!this.config?.entity || this.config.entity===s.entity_id));
    this.message=matches.length>1 ? "Mehrere Becken – entity auf den Sensor Offene Vermutungen setzen." :
      "Riffwächter wartet auf Daten.";
    const next=matches.length===1 ? matches[0] : null;
    if(next!==this.last){this.last=next;this.render();}
  }
  render() {
    const s=this.last, root=this.shadowRoot;
    root.innerHTML=`<style>
      ha-card{padding:18px;color:var(--primary-text-color);font:inherit}
      header,nav,footer{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
      header{justify-content:space-between;font-size:19px;font-weight:600}
      small{font-size:13px;color:var(--secondary-text-color);line-height:1.55}
      #count{font-size:13px;padding:5px 10px;border-radius:20px;background:#15877c20}
      #count.open{background:#e5a52830}
      nav{margin-top:12px} article{margin-top:14px;border-top:1px solid var(--divider-color,#aaa5);padding-top:14px}
      h3{margin:8px 0;font-size:17px}p{line-height:1.45;margin:10px 0}
      button,select{font:inherit;color:inherit;background:var(--secondary-background-color,#8881);border:1px solid var(--divider-color,#8885);padding:9px;border-radius:12px;min-height:44px;cursor:pointer}
      select{width:100%;margin-top:10px}button:hover{border-color:var(--primary-color)}
      button.active{background:#11695f;color:white}footer button{flex:1}
      [role=alert]{color:var(--error-color)}button:disabled{opacity:.55}
    </style><ha-card><header>Riffwächter<span id="count"></span></header><main></main><div role="alert"></div></ha-card>`;
    const main=root.querySelector("main");
    const add=(parent,tag,text)=>{const el=document.createElement(tag);el.textContent=text;parent.append(el);return el};
    if(!s){add(main,"p",this.message||"Warte auf Daten");return;}
    const all=[...(s.attributes.events||[])].reverse(), pending=all.filter(e=>e.state==="Offen");
    this.count=pending.length;
    const count=root.querySelector("#count");
    count.textContent=this.count ? this.count+" offen" : "Keine offenen Vermutungen";
    count.classList.toggle("open",!!this.count);
    const date=t=>new Date(t*1000).toLocaleString("de-DE",{dateStyle:"medium",timeStyle:"short"});
    const latest=Math.max(0,...all.map(e=>e.answered||0));
    if(latest)add(main,"small","Letzte Rückmeldung · "+date(latest));
    if(!all.length)return;
    const nav=add(main,"nav","");
    for(const [history,name] of [[false,"Offen"],[true,"Verlauf"]]){
      const b=add(nav,"button",name);b.classList.toggle("active",history===!!this.history);
      b.onclick=()=>{this.history=history;this.id=null;this.render()};
    }
    const rows=this.history?all:pending;
    if(!rows.length)return;
    const e=rows.find(x=>x.id===this.id)||rows[0];
    if(rows.length>1){
      const list=add(main,"select","");list.setAttribute("aria-label","Vermutung auswählen");
      rows.forEach(x=>{const o=add(list,"option",date(x.t)+" · "+x.title+" · "+x.state);o.value=x.id});
      list.value=e.id;list.onchange=()=>{this.id=list.value;this.render()};
    }
    const box=add(main,"article","");
    add(box,"small",date(e.t)+" · "+e.state+" · Sicherheit: "+e.confidence);
    add(box,"h3",e.title+"?");
    add(box,"p",e.reason);
    const impact={rm:"Betroffene Proben bleiben bei Bestätigung vom Offset ausgeschlossen.",
      aw:"Bestätigung setzt den Startpunkt für die Drift auf diese Messung.",
      replace:"Bestätigung startet die Atemkalkbeobachtung ab diesem Zeitpunkt neu.",
      major:"Bestätigung pausiert das Referenzlernen bis 48 Stunden nach dem Ereignis.",
      dose:"Die gemessenen Zugaben bleiben erhalten. Bei Ablehnung wird der Dosierverlauf weiter geprüft."};
    add(box,"p",impact[e.kind]||"Die Bewertung beeinflusst künftige Einschätzungen. Warnungen bleiben aktiv.");
    if(e.state==="Zurückgestellt")add(box,"p","Wieder offen ab "+date(e.until));
    if(e.answered)add(box,"small","Entscheidung ändern · zuletzt "+date(e.answered));
    const footer=add(box,"footer","");
    for(const [action,label] of [["yes","Bestätigen"],["no","Verwerfen"],["later","Später (6 h)"]]){
      const b=add(footer,"button",label);
      if(action==="yes")b.className="active";
      b.disabled=!!this.busy;
      b.onclick=async()=>{
        if(this.busy)return;
        this.busy=true;this.render();
        let error="";
        try{
          await this.h.callService("riffwaechter","rueckmeldung",
            {entity_id:s.entity_id,event:e.id,revision:e.rev,action});
        }catch(err){error=err.message||"Rückmeldung fehlgeschlagen";}
        finally{this.busy=false;this.render();root.querySelector("[role=alert]").textContent=error;}
      };
    }
  }
}
if(!customElements.get("riffwaechter-feedback-card")){
  customElements.define("riffwaechter-feedback-card",RiffFeedback);
  (window.customCards ||= []).push({type:"riffwaechter-feedback-card",name:"Riffwächter – Rückmeldungen",description:"Vermutungen prüfen und Entscheidungen ändern."});
}
