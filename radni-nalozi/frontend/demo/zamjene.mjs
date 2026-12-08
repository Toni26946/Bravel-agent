// DEMO instanca (radni-nalozi-demo, Toni 07.12.2026.): zamjene teksta u demo buildu.
// Živi portal ih NE koristi (samo `vite build --mode demo`). Redoslijed je bitan: dulje prvo.
// Isti popis (za backend) je u backend/app/demo.py → ZAMJENE.
export const ZAMJENE = [
  ['Bravel d.o.o. · Zagrebačka 146, 10340 Vrbovec', 'Demo Servis d.o.o. · Industrijska 12, 10000 Zagreb'],
  ['Zagrebačka 146, 10340 Vrbovec', 'Industrijska 12, 10000 Zagreb'],
  ['bravel@bravel.hr', 'info@demo-servis.hr'],
  ['+385 1 6539 991', '+385 1 555 0101'],
  ['+385 1 6539 914', '+385 1 555 0102'],
  ['+385 1 2790 563', '+385 1 555 0103'],
  ['Bravel d.o.o.', 'Demo Servis d.o.o.'],
  ['bravel-logo.png', 'demo-logo.svg'],
  ['bravel-api-test.zgdata.hr', 'erp.primjer.hr'],
  ['Kobeščak Davor\\nAzinović Mario\\nKarthik Raju', 'Horvat Ivan\\nKovačević Marko\\nBabić Luka'],
  ['Bravel Radni Nalozi', 'Radni nalozi'],
  ['Bravel Nalozi', 'Radni nalozi'],
  ['BRAVEL LOGS', 'DEMO LOGISTIKA'],
  ['Bravel Logs', 'Demo Logistika'],
  ['BRAVEL', 'DEMO SERVIS'],
  ['TEREN Bad Soden', 'TEREN 2'],
  ['Bad Soden', 'Područna radiona'],
  ['RAD U RADIONI VRBOVEC', 'RAD U RADIONI'],
  ['ČIŠĆENJE BREZANI', 'ČIŠĆENJE DVORIŠTA'],
  ['ČIŠĆENJE CENTAR STAN', 'ČIŠĆENJE STANA'],
  ['Vrbovec', 'Zagreb'],
  ['Bravel radiona', 'Radiona'],
  ['Bravela', 'radione'],
  ['Bravel ', ''],
  ['Bravel', 'Demo Servis'],
  // Demo ne smije otkrivati šumarski transport (Toni 08.12.2026.) — isto kao backend demo.ZAMJENE_SUME.
  ['Brzi posmaci jastuka štica', 'Brze spojke nadogradnje'],
  ['JASTUCI I ŠTICE', 'STRANICE I CERADE'],
  ['jastuka štica', 'stranica'],
  ['ŠTICE', 'STRANICE'], ['Štice', 'Stranice'], ['štice', 'stranice'], ['štica', 'stranica'], ['ŠTIC', 'STRANIC'],
  ['tegljač/dizalica/šlepa/prikolica', 'tegljač/kamion/poluprikolica/prikolica'],
  ['tractor unit/crane truck/semi-trailer/trailer', 'tractor unit/truck/semi-trailer/trailer'],
  ['TEGLJAČ / DIZALICA', 'TEGLJAČ / KAMION'],
  ['dizalice za trupce', 'nadogradnje'],
  ['DIJELOVI DIZALICE', 'DIJELOVI NADOGRADNJE'],
  ['Škare za dizalice', 'Hidraulične škare'],
  ['Dizaličar', 'Kamion'], ['dizaličar', 'kamion'], ['dizalicar', 'kamion'],
  ['DIZALICA', 'KAMION'], ['DIZALICE', 'NADOGRADNJE'], ['DIZALIC', 'NADOGRADNJ'],
  ['Dizalica', 'Nadogradnja'], ['Dizalice', 'Nadogradnje'], ['dizalica', 'nadogradnja'],
  ['dizalice', 'nadogradnje'], ['dizalicu', 'nadogradnju'], ['dizalici', 'nadogradnji'], ['dizalic', 'nadogradnj'],
  ['CRANE TRUCK', 'TRUCK'], ['crane truck', 'truck'], ['Crane', 'Body'], ['crane', 'body'],
  ['trupaca', 'tereta'], ['trupce', 'teret'], ['trupci', 'teret'], ['trupac', 'teret'], ['Trupci', 'Teret'],
  ['drvne industrije', 'industrije'], ['drvna industrija', 'industrija'], ['drvnu industriju', 'industriju'],
  ['pilane', 'skladišta'], ['pilana', 'skladište'], ['pilanu', 'skladište'], ['pilani', 'skladištu'],
  ['šumarski', 'terenski'], ['šumski', 'terenski'], ['šumske', 'terenske'], ['šumskih', 'terenskih'],
  ['šuma', 'teren'], ['šume', 'terena'], ['šumu', 'teren'],
  ['LOGLIFT', 'HIAB'], ['Loglift', 'Hiab'], ['EPSILON', 'HIAB'], ['Epsilon', 'Hiab'], ['JONSERED', 'HIAB'],
  ['timber', 'cargo'], ['Timber', 'Cargo'],
]

// Riječi koje u demo buildu ne smiju ostati (provjera u zavrsi.mjs i backend testu).
export const ZABRANJENO_SUMA = /trupc|trupac|trupac|drvn[aeiu]|pilan[aeiu]|šum(a|e|u|sk|ar)|loglift|epsilon|jonsered|palfinger|grajfer|grabilic|dizali|štic|crane|timber/i

export function zamijeni(tekst) {
  let t = tekst
  for (const [a, b] of ZAMJENE) t = t.split(a).join(b)
  return t
}
