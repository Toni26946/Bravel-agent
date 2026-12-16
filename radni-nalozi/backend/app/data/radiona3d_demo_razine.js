// ================================================================ DEMO: razine prikaza (krov / radiona / dvorište)
// Samo u demu (umeće je demo.radiona3d). Izbor razine: Krov = hala zatvorena, izgled izvana; Radiona = krov
// skinut, vozila na mjestima s oznakom (GB, nalog, stanje u boji) i bojom mjesta na podu; Dvorište = hala je
// samo tlocrt, oznake dobiju vozila vani (čekaju red, čekaju dio, gotova čekaju preuzimanje).
// Stanja su iz demo naloga (izmišljeni podaci); demo nema kamere ni GPS-a, pa mjesto u dvorištu bira stranica.
function rnDemoRazine(){
  var BOJA={rad:"#2f9e63",dio:"#e0902a",stoji:"#d2382c",gotovo:"#2c7be0",red:"#8c939b"};
  var TEKST={rad:"U radu",dio:"Čeka dio",stoji:"Stoji",gotovo:"Gotovo",red:"Na redu"};
  var razina="radiona", dvor=[], dvorKl=null, dvorG=new THREE.Group(), nevM=new THREE.MeshBasicMaterial({visible:false}), pv=new THREE.Vector3();
  scene.add(dvorG);
  POGLEDI.krov={p:[34,34,70],t:[0,0,6]}; POGLEDI.rzdvor={p:[36,84,84],t:[-3,0,-10]};

  var st=document.createElement("style");
  st.textContent=[
    ".tag.gb.rz{white-space:nowrap;text-align:left;line-height:1.25;padding:5px 9px 5px 8px;border-radius:10px;border-left:5px solid var(--rzc)}",
    ".tag.gb.rz .rz-n{font-weight:500;opacity:.75}",
    ".tag.gb.rz .rz-2{display:block;margin-top:1px;font:600 11px/1.3 var(--f-body);color:var(--rzs)}",
    ".tag.gb.rz .rz-t{display:none}",
    ".rz-rad{--rzc:#2f9e63;--rzs:#6ee0a4}.rz-dio{--rzc:#e0902a;--rzs:#ffc36b}.rz-stoji{--rzc:#d2382c;--rzs:#ff8a7d}",
    ".rz-gotovo{--rzc:#2c7be0;--rzs:#7fb6ff}.rz-red{--rzc:#8c939b;--rzs:#cfd4d9}",
    ".rz-krov .lbls>*,.rz-dvoriste .lbls>*:not(.dv),.rz-radiona .lbls>.dv{display:none!important}",
    ".rz-kl{position:absolute;left:12px;bottom:46px;z-index:3;background:rgba(24,22,19,.9);border-radius:16px;padding:8px 10px 8px 12px;box-shadow:0 4px 16px rgba(0,0,0,.35)}",
    ".rz-nas{font:700 10px var(--f-body);letter-spacing:.1em;text-transform:uppercase;color:#a7a39b;margin:2px 0 4px 2px}",
    ".rz-niz{position:relative;display:flex;flex-direction:column}",
    ".rz-niz::before{content:'';position:absolute;left:7px;top:19px;bottom:19px;width:2px;background:#57534d}",
    ".rz-b{position:relative;display:flex;align-items:center;gap:8px;height:38px;border:0;background:none;padding:0;cursor:pointer;font:600 13px var(--f-body);color:#d8d5cf;text-align:left}",
    ".rz-b::before{content:'';flex:none;position:relative;z-index:1;width:10px;height:10px;margin:0 3px;border-radius:50%;background:#6d6a64;border:2px solid #3a3733;box-sizing:border-box}",
    ".rz-b span{padding:5px 10px;border-radius:999px;white-space:nowrap}.rz-b i{font-style:normal;margin-right:5px}",
    ".rz-b:hover span{background:rgba(255,255,255,.12)}",
    ".rz-b.on::before{width:16px;height:16px;margin:0;background:#e07f2e;border-color:#fff}",
    ".rz-b.on span,.rz-b.on:hover span{background:#e07f2e;color:#fff;font-weight:700}",
    ".rz-b:focus-visible span{outline:2px solid #fff}",
    ".rz-leg{position:absolute;left:12px;bottom:10px;z-index:3;background:rgba(24,22,19,.9);border-radius:999px;padding:6px 12px;font:600 11px var(--f-body);color:#e9e6df;display:flex;gap:12px;pointer-events:none;white-space:nowrap}",
    ".rz-leg i{display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:5px}",
    ".rz-krov .rz-leg{visibility:hidden}",
    ".rz-otv{display:block;margin-top:12px;text-align:center;background:#e07f2e;color:#fff;font:700 13px var(--f-body);padding:9px 10px;border-radius:10px;text-decoration:none}",
    ".rz-otv:hover{background:#c96c1f}",
    "@media (max-width:560px){",
    ".tag.gb.rz{border-left:0;border-radius:999px;padding:3px 8px 3px 6px}",
    ".tag.gb.rz .rz-n,.tag.gb.rz .rz-2{display:none}",
    ".tag.gb.rz .rz-t{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--rzs);margin-right:5px}",
    ".rz-kl{left:10px;right:10px;bottom:10px;border-radius:999px;padding:4px}",
    ".rz-nas,.rz-niz::before,.rz-b::before,.rz-b i{display:none}",
    ".rz-niz{flex-direction:row;gap:2px}",
    ".rz-b{flex:1;height:auto;justify-content:center}",
    ".rz-b span{flex:1;text-align:center;padding:8px 6px}",
    ".rz-leg{left:10px;bottom:58px;font-size:10.5px;gap:9px;padding:5px 11px}",
    ".rz-kart .rz-kl,.rz-kart .rz-leg{display:none}",
    "}"].join("\n");
  document.head.appendChild(st);

  var kl=document.createElement("div"); kl.className="rz-kl"; kl.setAttribute("role","group"); kl.setAttribute("aria-label","Razina prikaza");
  kl.innerHTML='<div class="rz-nas">Razina</div><div class="rz-niz">'+
    [["krov","🏠","Krov"],["radiona","🔧","Radiona"],["dvoriste","🅿️","Dvorište"]].map(function(r){
      return '<button type="button" class="rz-b" data-r="'+r[0]+'"><span><i aria-hidden="true">'+r[1]+'</i>'+r[2]+'</span></button>'; }).join("")+'</div>';
  stage.appendChild(kl);
  var leg=document.createElement("div"); leg.className="rz-leg"; stage.appendChild(leg);
  function legenda(){ return (razina==="dvoriste"?["red","dio","gotovo"]:["rad","dio","stoji","gotovo"]).map(function(s){
    return '<span><i style="background:'+BOJA[s]+'"></i>'+TEKST[s]+'</span>'; }).join(""); }

  // stanje vozila iz njegovog naloga; vozilo vani bez posla u tijeku „čeka red", u hali „stoji"
  function stanjeNaloga(n,vani){ if(!n) return null; var svi=0, got=0, radi=false, dio=n.status==="ceka_dijelove";
    n.ops.forEach(function(op){ op.z.forEach(function(z){ svi++; if(z.gotovo) got++; if(z.radi||(z.r&&z.r.length)) radi=true; if(z.dijelovi) dio=true; }); });
    return n.zatvoren||(svi&&got===svi)?"gotovo":radi?"rad":dio?"dio":vani?"red":"stoji"; }
  function kratkiBroj(n){ var m=String(n.broj||"").match(/(\d+)\s*$/); return m?"RN "+(+m[1]):n.id!=null?"RN "+n.id:""; }
  function oznaci(t,o,izvan,vani){ if(izvan||!o.gb||o.provjeri) return null;
    var s=stanjeNaloga(o.nalog,vani); if(!s) return null;
    var tekst=TEKST[s]+(vani&&s==="gotovo"?" · čeka preuzimanje":vani&&s==="red"&&o.nalog.prioritet==="hitan"?" · hitno":""), br=kratkiBroj(o.nalog);
    t.classList.add("rz","rz-"+s);
    t.innerHTML='<i class="rz-t"></i>GB '+esc(o.gb)+(br?'<span class="rz-n"> · '+esc(br)+'</span>':'')+'<span class="rz-2">● '+tekst+'</span>';
    t.title="GB "+o.gb+(o.naziv?" · "+o.naziv:"")+" · "+tekst; return s; }

  // boja mjesta na podu = stanje naloga vozila na njemu (samo razina Radiona); slobodno mjesto ostaje bez boje
  function pod(){ MJESTA.forEach(function(m){ var s=stanje[m.id], p=podloge[m.id], k=null;
    if(razina==="radiona"&&s&&s.v) s.v.forEach(function(o){ if(!k&&o.gb&&!o.provjeri) k=stanjeNaloga(o.nalog,false); });
    if(k){ p.material.color.set(BOJA[k]); p.material.opacity=.2; } else p.material.opacity=0; }); }

  function prije(){ var k;
    if(razina==="krov"){ KROV.visible=true; for(k in ZG) ZG[k].visible=true; }
    else if(razina==="dvoriste"){ KROV.visible=false; for(k in ZG) ZG[k].visible=false; }
    vozilaG.visible=OPREMA.visible=razina!=="dvoriste";
    pod(); stage.classList.toggle("rz-kart",!nalogEl.hidden); }

  // oznake vozila u dvorištu: bliža prva, oznaka koja bi prekrila već postavljenu digne se iznad nje
  function poslije(){ if(razina!=="dvoriste") return;
    var w=stage.clientWidth, h=stage.clientHeight, vid=[], zauz=[];
    dvor.forEach(function(d){ pv.copy(d.vrh).project(cam);
      if(pv.z>1||pv.z<-1){ d.el.style.display="none"; return; }
      d.x=(pv.x+1)/2*w; d.y=(1-pv.y)/2*h; d.d=pv.z; vid.push(d); });
    vid.sort(function(a,b){ return a.d-b.d; }).forEach(function(d){
      d.el.style.display=""; if(!d.w){ d.w=d.el.offsetWidth; d.h=d.el.offsetHeight; }
      var y=d.y, n=0;
      while(n<5&&zauz.some(function(r){ return Math.abs(r.x-d.x)<(r.w+d.w)/2+3&&Math.abs(r.y-y)<(r.h+d.h)/2+2; })){ y-=d.h+3; n++; }
      zauz.push({x:d.x,y:y,w:d.w,h:d.h}); d.el.style.left=d.x+"px"; d.el.style.top=y+"px"; }); }

  // vozila u dvorištu (poslužitelj: otvoreni nalozi čije vozilo nije u hali + nalozi zatvoreni zadnjih dana).
  // Svako dobije jedno parkirano vozilo iste vrste; raspored je uvijek isti za isti popis.
  function dvoriste(lista){ lista=lista||[];
    var kljuc=JSON.stringify(lista.map(function(v){ var n=v.nalog||{}; return [v.gb,v.zatvoren,n.id,n.cekaDijelove,n.hitno,(n.ops||[]).map(function(o){ return o.status; })]; }));
    if(kljuc===dvorKl) return; dvorKl=kljuc;
    dvor.forEach(function(d){ d.el.remove(); dvorG.remove(d.g); d.g.children[0].geometry.dispose(); }); dvor=[];
    var mj=((window.RN_DEMO_OKOLICA||{}).vozila||[]).filter(function(m){ return !m.komb; }), br={};
    mj.forEach(function(m){ m.uzeto=false; });
    function izaberi(t){ var kand=mj.filter(function(m){ return m.t===t; });
      if(!kand.length) kand=mj.filter(function(m){ return jePrik(m.t)===jePrik(t); });
      var i=br[t]=(br[t]||0)+1;
      for(var k=0;k<kand.length;k++){ var m=kand[(i*3-1+k)%kand.length]; if(!m.uzeto){ m.uzeto=true; return m; } }
      return null; }
    lista.forEach(function(v){ if(!v.gb||!v.nalog) return;
      var tip=(v.tip||"").toLowerCase(), t=/polupri/.test(tip)?"slepa":/prikol/.test(tip)?"prikolica":/tegl/.test(tip)?"tegljac":"dizalicar", m=izaberi(t); if(!m) return;
      var sx=m.bb.max.x-m.bb.min.x, sy=m.bb.max.y, sz=m.bb.max.z-m.bb.min.z, g=new THREE.Group(), me=new THREE.Mesh(new THREE.BoxGeometry(sx,sy,sz),nevM);
      me.position.y=sy/2; g.add(me); g.position.set((m.bb.min.x+m.bb.max.x)/2,0,(m.bb.min.z+m.bb.max.z)/2);
      var nal=rnNalog(v.nalog); nal.zatvoren=v.zatvoren||null;
      var o={t:m.t,gb:v.gb,naziv:v.vozilo||"",nalog:nal,vani:true};
      g.userData.voz={mjesto:"dvorište",o:o}; dvorG.add(g);
      var el=document.createElement("div"); el.className="tag gb dv"; el.textContent="GB "+v.gb; el.style.display="none";
      oznaci(el,o,false,true); el.onclick=function(){ otvoriNalog(g); }; lblBox.appendChild(el);
      dvor.push({el:el,g:g,vrh:new THREE.Vector3(g.position.x,sy+.5,g.position.z),w:0,h:0}); });
    dvorG.updateMatrixWorld(true); }

  // prozor naloga: vozilo u dvorištu ima svoj opis; nalog se može otvoriti u portalu
  function kartica(g){ var o=g.userData.voz.o, n=o.nalog, sub=nalogSad.querySelector(".n-sub"), red=nalogSad.querySelector(".n-red");
    if(o.vani&&sub){ var s=stanjeNaloga(n,true); sub.textContent="Dvorište · "+(s==="gotovo"?"gotovo, čeka preuzimanje":s==="dio"?"čeka dio":s==="rad"?"u radu":"čeka mjesto u hali"); }
    if(n&&n.zatvoren&&red) red.innerHTML='<span class="st gotov">Zatvoren</span><span class="n-sub">zatvoren '+esc(n.zatvoren)+'</span>';
    if(n&&n.id!=null){ var a=document.createElement("a"); a.className="rz-otv"; a.href="/nalozi/"+encodeURIComponent(n.id); a.target="_top"; a.rel="noopener";
      a.textContent="Otvori nalog"+(n.broj?" "+n.broj:"")+" →"; nalogSad.appendChild(a); } }

  var KADAR={krov:"krov",radiona:"pregled",dvoriste:"rzdvor"};
  function postavi(r,sLetom){ if(r===razina||!KADAR[r]) return; razina=r; zatvoriNalog();
    ["krov","radiona","dvoriste"].forEach(function(x){ stage.classList.toggle("rz-"+x,x===r); });
    kl.querySelectorAll(".rz-b").forEach(function(b){ var on=b.getAttribute("data-r")===r; b.classList.toggle("on",on); b.setAttribute("aria-pressed",on?"true":"false"); });
    leg.innerHTML=legenda(); if(sLetom!==false) pogled(KADAR[r]); }
  kl.addEventListener("click",function(e){ var b=e.target.closest(".rz-b"); if(b) postavi(b.getAttribute("data-r")); });
  // gumbi pogleda u hali (Pregled, Odozgo, Unutra, Izbliza, Izlaz i ulaz, Skladište) vraćaju razinu Radiona
  document.getElementById("views").addEventListener("click",function(e){ var b=e.target.closest(".vbtn");
    if(b&&b.id!=="puno"&&b.getAttribute("data-v")!=="dvoriste") postavi("radiona",false); },true);
  razina=""; postavi("radiona",false);

  return {oznaka:function(t,o,izvan){ oznaci(t,o,izvan,false); },prije:prije,poslije:poslije,kartica:kartica,dvoriste:dvoriste,postavi:postavi,
    razina:function(){ return razina; },klik:function(){ return razina==="radiona"?vozilaG.children:razina==="dvoriste"?dvorG.children:[]; },
    stanje:function(){ return {razina:razina,dvoriste:dvor.map(function(d){ return d.el.textContent; })}; }};
}
