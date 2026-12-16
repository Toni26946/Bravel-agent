// ================================================================ DEMO: izmišljena okolica radione
// Samo u demu (umeće je demo.radiona3d): nacrtano dvorište oko hale – ograda, ulaz s rampom, parkirana
// vozila, upravna zgrada, interna crpka, cesta, susjedne hale. Sve izmišljeno, bez natpisa i oznaka.
// Prava stranica ovo nema (tamo je okolica sken stvarnog dvorišta).
function rnDemoOkolica(){
  var G=new THREE.Group(), VG=new THREE.Group(), SJ=new THREE.Group(), i, rnd=mulberry(41);
  var X0=-58, X1=58, Z0=-52, Z1=60, UL0=2, UL1=16;
  function ploha(x0,z0,x1,z1,rupa){ var sh=new THREE.Shape(); sh.moveTo(x0,-z0); sh.lineTo(x1,-z0); sh.lineTo(x1,-z1); sh.lineTo(x0,-z1); sh.closePath();
    if(rupa){ var h=new THREE.Path(); h.moveTo(rupa[0],-rupa[1]); h.lineTo(rupa[0],-rupa[3]); h.lineTo(rupa[2],-rupa[3]); h.lineTo(rupa[2],-rupa[1]); h.closePath(); sh.holes.push(h); }
    var g=new THREE.ShapeGeometry(sh); g.rotateX(-Math.PI/2); return g; }

  // ---- meke sjene ispod vozila i zgrada (sunce u modelu baca prave sjene samo u hali i tik oko nje)
  var sc=platno(64,64), sg=sc.getContext("2d"); sg.shadowColor="rgba(0,0,0,1)"; sg.shadowBlur=7; sg.shadowOffsetX=200; sg.fillStyle="#000"; sg.fillRect(-200+7,7,50,50);
  var sjM=new THREE.MeshBasicMaterial({map:tex(sc),transparent:true,opacity:.5,depthWrite:false});
  function sjenka(x0,z0,x1,z1){ var w=(x1-x0)/.78, d=(z1-z0)/.78, p=new THREE.Mesh(new THREE.PlaneGeometry(w,d),sjM);
    p.rotation.x=-Math.PI/2; p.position.set((x0+x1)/2,-.014,(z0+z1)/2); SJ.add(p); }
  function sjenaZgrade(cx,cz,w,d,h){ sjenka(cx-w/2,cz-d/2-h*.7,cx+w/2+h*.55,cz+d/2); }

  // ---- tlo: asfalt dvorišta, trava okolo, prilaz i cesta
  var asf=OKOLICA[0];
  asf.geometry.dispose(); asf.geometry=ploha(X0,Z0,X1,Z1,[-(hx+1.5),-(hz+1.5),hx+1.5,hz+1.5]);
  var tc=platno(256,256), tg=tc.getContext("2d");
  tg.fillStyle="#70894f"; tg.fillRect(0,0,256,256);
  for(i=0;i<9000;i++){ var v=rnd(); tg.fillStyle="rgba("+Math.floor(72+v*66)+","+Math.floor(104+v*58)+","+Math.floor(52+v*38)+",.35)"; tg.fillRect(rnd()*256,rnd()*256,1+rnd()*3,1+rnd()*3); }
  var trava=new THREE.Mesh(ploha(-700,-700,700,700,[X0,Z0,X1,Z1]),new THREE.MeshStandardMaterial({map:tex(tc,.09,.09),roughness:1,metalness:0,envMapIntensity:ENV}));
  trava.position.y=-.12; trava.receiveShadow=true; scene.add(trava);
  var cestaM=mat("#44474b",.95,0), bijM=mat("#e6e6df",.85,0);
  var prilaz=new THREE.Mesh(ploha(UL0,Z1-.05,UL1,66),asf.material); prilaz.position.y=-.03; G.add(prilaz);
  var cesta=new THREE.Mesh(ploha(-260,66,260,74),cestaM); cesta.position.y=-.03; G.add(cesta);
  function crta(x0,z0,x1,z1,s){ s=s||.14; box(Math.max(s,Math.abs(x1-x0)),.012,Math.max(s,Math.abs(z1-z0)),bijM,(x0+x1)/2,-.022,(z0+z1)/2,G); }
  for(i=-256;i<256;i+=8) crta(i,70,i+3.5,70);
  crta(-260,66.25,UL0-1,66.25); crta(UL1+1,66.25,260,66.25); crta(-260,73.75,260,73.75);

  // ---- parkirna mjesta: red iza hale (kamioni i kompozicije), red uz lijevu ogradu (priključna vozila), osobna vozila
  var SIR=4, RED_X0=-44, RED_Z0=-50.5, RED_Z1=-31.5, BR_RED=22, LX0=-56.5, LX1=-40, LZ0=-34, BR_L=16;
  for(i=0;i<=BR_RED;i++) crta(RED_X0+i*SIR,RED_Z0,RED_X0+i*SIR,RED_Z1);
  for(i=0;i<=BR_L;i++) crta(LX0,LZ0+i*SIR,LX1,LZ0+i*SIR);
  for(i=0;i<=5;i++) crta(26.2+i*2.8,9.5,26.2+i*2.8,14.5,.1);

  // ---- ograda oko dvorišta (betonski rub, stupovi, žičana mreža)
  var oc=platno(64,64), og=oc.getContext("2d"); og.clearRect(0,0,64,64); og.fillStyle="#56625d";
  for(i=0;i<64;i+=16) og.fillRect(i,0,2,64);
  og.fillRect(0,0,64,2); og.fillRect(0,31,64,2);
  var mrezaM=new THREE.MeshStandardMaterial({map:tex(oc,1,1),transparent:true,depthWrite:false,side:THREE.DoubleSide,roughness:.6,metalness:.3});
  var stupM=mat("#4d5954",.5,.5), rubM=mat("#9a978f",.95,0), antM=mat("#3a4046",.5,.5), stak=mat("#2f4c66",.12,.5);
  function ograda(x0,z0,x1,z1){ var dx=x1-x0, dz=z1-z0, L=Math.sqrt(dx*dx+dz*dz), n=Math.max(1,Math.round(L/3)), cx=(x0+x1)/2, cz=(z0+z1)/2, uzX=Math.abs(dx)>Math.abs(dz);
    box(uzX?L:.26,.42,uzX?.26:L,rubM,cx,.04,cz,G);
    var p=new THREE.Mesh(skalirajUV(new THREE.PlaneGeometry(L,1.9),L/.8,1.9/.8),mrezaM); p.position.set(cx,1.2,cz); if(!uzX) p.rotation.y=Math.PI/2; G.add(p);
    box(uzX?L:.05,.05,uzX?.05:L,stupM,cx,2.15,cz,G);
    for(var j=0;j<=n;j++){ var s=cyl(.04,.04,2.0,stupM,6,G); s.position.set(x0+dx*j/n,1.25,z0+dz*j/n); } }
  ograda(X0,Z0,X1,Z0); ograda(X0,Z0,X0,Z1); ograda(X1,Z0,X1,Z1); ograda(X0,Z1,UL0,Z1); ograda(UL1,Z1,X1,Z1);

  // ---- ulaz: stupovi, otvorena klizna vrata, portirnica, podignuta rampa
  [UL0,UL1].forEach(function(x){ box(.4,2.5,.4,antM,x,1.25,Z1,G); });
  (function(){ var L=13.6, cx=UL1+.5+L/2, z=Z1-.5, j; box(L,.1,.08,antM,cx,2.2,z,G); box(L,.14,.1,antM,cx,.3,z,G);
    for(j=0;j<=30;j++) box(.05,1.85,.05,antM,cx-L/2+.03+j*(L-.06)/30,1.25,z,G); })();
  (function(){ var x=19.4, z=55.4, fas=mat("#e3e1da",.85,0);
    box(3.2,2.7,3.2,fas,x,1.35,z,G); box(3.9,.14,3.9,antM,x,2.77,z,G);
    box(3.26,.9,2.4,stak,x,1.65,z,G); box(2.4,.9,3.26,stak,x,1.65,z,G); sjenaZgrade(x,z,3.2,3.2,2.7); })();
  (function(){ var x=UL1-.9, z=Z1-2.4, crv=mat("#c8281e",.5,.1), bij=mat("#f1f1ec",.5,.1), kut=1.05, d=.9, j;
    box(.34,1.1,.34,mat("#e0b00a",.55,.1),x,.55,z,G);
    for(j=0;j<7;j++) greda([x-Math.cos(kut)*d*j,1.0+Math.sin(kut)*d*j,z],[x-Math.cos(kut)*d*(j+1),1.0+Math.sin(kut)*d*(j+1),z],.1,.06,j%2?bij:crv,G,.01); })();

  // ---- upravna zgrada desno od hale (dva kata, trake prozora) i osobna vozila pred njom
  (function(){ var cx=33, cz=-2, w=14, d=20, h=7.2, fas=mat("#e4e2dc",.85,0), j;
    box(w,h+.2,d,fas,cx,h/2-.1,cz,G); box(w+.06,.5,d+.06,mat("#8a877f",.93,0),cx,.25,cz,G); box(w+.3,.3,d+.3,antM,cx,h+.15,cz,G);
    [2.0,5.2].forEach(function(y){ box(w-1.6,1.35,d+.08,stak,cx,y,cz,G); box(w+.08,1.35,d-1.6,stak,cx,y,cz,G);
      for(j=0;j<=8;j++) box(.1,1.35,d+.12,fas,cx-(w-1.6)/2+j*(w-1.6)/8,y,cz,G);
      for(j=0;j<=12;j++) box(w+.12,1.35,.1,fas,cx,y,cz-(d-1.6)/2+j*(d-1.6)/12,G); });
    box(2.2,2.4,.14,stak,cx-3,1.2,cz+d/2+.02,G); box(3.4,.14,1.8,antM,cx-3,2.65,cz+d/2+.9,G);
    box(2,.9,1.4,mat("#b9bec2",.5,.5),cx+2,h+.75,cz-4,G); box(1.4,.7,1.4,mat("#b9bec2",.5,.5),cx-2.5,h+.65,cz+3,G);
    sjenaZgrade(cx,cz,w,d,h); })();
  function auto(c,x,z){ var g=new THREE.Group();
    rbox(1.78,.6,4.3,.18,mat(c,.35,.55),0,.62,0,g); rbox(1.62,.52,2.3,.2,mat("#222a32",.15,.4),0,1.16,.2,g);
    [[-.84,-1.38],[.84,-1.38],[-.84,1.32],[.84,1.32]].forEach(function(p){ var k=cyl(.32,.32,.2,crnoM,14,g); k.rotation.z=Math.PI/2; k.position.set(p[0],.32,p[1]); });
    g.position.set(x,0,z); G.add(g); sjenka(x-1.0,z-2.6,x+1.4,z+2.25); }
  [["#8d2a2a",0],["#d9dcde",1],["#2b2f36",3],["#3b5f8c",4]].forEach(function(a){ auto(a[0],27.6+a[1]*2.8,12); });

  // ---- interna crpka: nadstrešnica, otok s dva agregata
  (function(){ var cx=-44, cz=46, bij=mat("#f1f1ec",.6,0), pl=mat("#1f55a0",.5,.2);
    rbox(7.5,.2,1.3,.06,betonM,cx,.07,cz,G);
    [-3,3].forEach(function(dx){ var s=cyl(.16,.16,4.8,bij,12,G); s.position.set(cx+dx,2.4,cz); });
    box(11,.5,8,bij,cx,5.0,cz,G);
    [-1,1].forEach(function(sd){ box(11.1,.5,.06,pl,cx,5.0,cz+sd*4.02,G); box(.06,.5,8.1,pl,cx+sd*5.52,5.0,cz,G); });
    [-1.4,1.4].forEach(function(dx){ rbox(.9,1.7,.55,.06,mat("#dfe3e6",.5,.2),cx+dx,1.02,cz,G); box(.6,.4,.58,mat("#1d2226",.3,.3),cx+dx,1.45,cz,G); });
    sjenka(cx-5.5+2.6,cz-4-3.2,cx+5.5+2.6,cz+4-3.2); })();

  // ---- rasvjetni stupovi i znakovi parkirališta
  var lampM=mat("#fffbe8",.3,0,{emissive:"#fff3c4",emissiveIntensity:.9});
  [[-56,-50],[0,-51],[56,-50],[-57,10],[57,24],[-56,58],[56,58],[-22,59]].forEach(function(p){ var d=Math.sqrt(p[0]*p[0]+p[1]*p[1]), ux=-p[0]/d, uz=-p[1]/d;
    var s=cyl(.07,.13,10,stupM,8,G); s.position.set(p[0],5,p[1]);
    sipka([p[0],9.9,p[1]],[p[0]+ux*1.2,9.9,p[1]+uz*1.2],.05,stupM,G,6); box(.8,.12,.8,antM,p[0]+ux*1.2,9.85,p[1]+uz*1.2,G); box(.6,.04,.6,lampM,p[0]+ux*1.2,9.77,p[1]+uz*1.2,G); });
  [[-39.4,-35.2,Math.PI/2],[-45.2,-30.9,0],[25.7,9.2,-Math.PI/2]].forEach(function(p){ var s=cyl(.035,.035,2.9,stupM,6,G); s.position.set(p[0],1.45,p[1]);
    [0,Math.PI].forEach(function(r){ var z=znak("P","#1f4f8f",.8); z.position.set(p[0]+Math.sin(p[2]+r)*.045,2.55,p[1]+Math.cos(p[2]+r)*.045); z.rotation.y=p[2]+r; G.add(z); }); });

  // ---- susjedne hale u daljini (obične kutije s trakom u boji, bez natpisa)
  [[-72,-106,46,30,9,"#c9cdd0","#2f62a8"],[6,-122,60,36,11,"#d6d3cb","#5d6368"],[88,-100,40,28,8,"#bcc3c8","#b93a2b"],[-124,-8,36,64,9,"#cfd2d4","#5d6368"],
   [122,12,40,70,10,"#d2cfc8","#2f62a8"],[-62,112,50,30,9,"#cdd0d2","#b93a2b"],[52,120,64,34,10,"#d8d5cd","#5d6368"]].forEach(function(s){
    box(s[2],s[4]+.3,s[3],mat(s[5],.8,.1),s[0],s[4]/2-.15,s[1],G); box(s[2]+.2,.9,s[3]+.2,mat(s[6],.6,.2),s[0],s[4]-.45,s[1],G); sjenaZgrade(s[0],s[1],s[2],s[3],s[4]); });

  // ---- vozila: isti modeli kao u hali, ali lakši (manje trokuta) i crtani kao kopije istog modela (InstancedMesh),
  // da dvorište puno vozila ne uspori prikaz – pogotovo na mobitelu
  var RBL={}, rboxPun=rbox, cylPun=cyl, gumaPun=gumaGeo, felgaPun=felgaGeo, naplatakPun=naplatakGeo;
  var gumaLaka=(function(){ var R=GUMA_R, h=GUMA_S/2; return new THREE.LatheGeometry([[.30,-h],[.47,-h],[R-.025,-h+.03],[R,-h+.09],[R,h-.09],[R-.025,h-.03],[.47,h],[.30,h]].map(function(q){ return new THREE.Vector2(q[0],q[1]); }),16); })();
  var felgaLaka=new THREE.CircleGeometry(.315,16), naplatakLaki=new THREE.CylinderGeometry(.315,.315,1,12,1,true);
  function laki(da){
    if(!da){ rbox=rboxPun; cyl=cylPun; gumaGeo=gumaPun; felgaGeo=felgaPun; naplatakGeo=naplatakPun; return; }
    rbox=function(w,h,d,r,m,x,y,z,par){ if(r<.05) return box(w,h,d,m,x,y,z,par);
      r=Math.max(.001,Math.min(r,w/2-.001,h/2-.001,d/2-.001)); var k=[w,h,d,r].join("_"); if(!RBL[k]) RBL[k]=new THREE.RoundedBoxGeometry(w,h,d,1,r);
      var me=sjena(new THREE.Mesh(RBL[k],m)); me.position.set(x||0,y||0,z||0); if(par) par.add(me); return me; };
    cyl=function(rt,rb,h,m,seg,par){ return cylPun(rt,rb,h,m,Math.min(seg||20,10),par); };
    gumaGeo=gumaLaka; felgaGeo=felgaLaka; naplatakGeo=naplatakLaki; }
  var VRSTE={}, TROKUTA=0, PARKIRANA=[];
  function vrsta(t,c){ var key=t+"|"+(c||""); if(VRSTE[key]) return VRSTE[key];
    var g; laki(true); try{ g=napravi(c?{t:t,c:c}:{t:t}).g; } finally{ laki(false); }
    g.traverse(function(o){ if(o.userData.dyn) o.userData.dyn=false; }); ispeci(g); g.updateMatrixWorld(true);
    return VRSTE[key]={g:g,m:[],bb:new THREE.Box3().setFromObject(g)}; }
  function stavi(t,c,x,z,rot,uKomb){ var e=vrsta(t,c), M=new THREE.Matrix4().makeRotationY(rot||0); M.setPosition(x,0,z); e.m.push(M);
    var bb=e.bb.clone().applyMatrix4(M); sjenka(bb.min.x-.2,bb.min.z-1.5,bb.max.x+1.2,bb.max.z+.2);
    if(z<Z1) PARKIRANA.push({t:t,bb:bb,komb:!!uKomb}); }
  function komb(x,z,rot,c){ stavi("tegljac",c,x,z,rot); stavi("slepa",null,x+Math.sin(rot)*7.45,z+Math.cos(rot)*7.45,rot,true); }
  var BOJE=["#2c5d8f","#e8e6df","#b3261e","#5d6368"], nb=0;
  ["K","K","","K","S","","K","K","T","","K","","S","K","","K","K","P","","K","K",""].forEach(function(v,j){ if(!v||(MOB&&j%2)) return;
    var x=RED_X0+SIR*(j+.5), c=BOJE[(nb++)%4];
    if(v==="K") komb(x,-34.9,Math.PI,c);
    else if(v==="T") stavi("tegljac",c,x,-34.9,Math.PI);
    else if(v==="S") stavi("dizalicar",v&&j===4?"#e8e6df":"#2c5d8f",x,-37.5,Math.PI);
    else stavi("slepa",null,x,-42.3,Math.PI); });
  ["P","P","","R","P","","P","R","P","","","P","P","","R","P"].forEach(function(v,j){ if(!v||(MOB&&j%2)) return;
    var z=LZ0+SIR*(j+.5);
    if(v==="P") stavi("slepa",null,-48.4,z,-Math.PI/2); else stavi("prikolica",null,-50.2,z,-Math.PI/2); });
  stavi("dizalicar","#e8e6df",-44,43.2,Math.PI/2);
  komb(50,34,0,"#e8e6df");
  komb(-70,71.9,Math.PI/2,"#5d6368");
  if(!MOB) komb(96,68.1,-Math.PI/2,"#2c5d8f");
  var L4=new THREE.Matrix4();
  for(var key in VRSTE){ (function(e){ e.g.traverse(function(o){ if(!o.isMesh) return;
    var im=new THREE.InstancedMesh(o.geometry,o.material,e.m.length);
    e.m.forEach(function(M,j){ im.setMatrixAt(j,L4.multiplyMatrices(M,o.matrixWorld)); });
    im.castShadow=false; im.receiveShadow=true; im.frustumCulled=false; VG.add(im);
    TROKUTA+=(o.geometry.index?o.geometry.index.count:o.geometry.attributes.position.count)/3*e.m.length; }); })(VRSTE[key]); }
  window.RN_DEMO_OKOLICA={vrsta:Object.keys(VRSTE).length,crtanja:VG.children.length,trokuta:Math.round(TROKUTA),vozila:PARKIRANA};

  G.traverse(function(o){ if(o.isMesh) o.castShadow=false; });
  ispeci(G); ispeci(SJ);
  scene.add(G); scene.add(VG); scene.add(SJ);
  OKOLICA.push(trava,G,VG,SJ);
}
