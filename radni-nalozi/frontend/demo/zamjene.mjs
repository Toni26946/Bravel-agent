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
]

export function zamijeni(tekst) {
  let t = tekst
  for (const [a, b] of ZAMJENE) t = t.split(a).join(b)
  return t
}
