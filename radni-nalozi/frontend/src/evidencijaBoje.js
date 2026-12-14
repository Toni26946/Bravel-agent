// Bojanje ćelija Evidencije radnog vremena po PROBLEMU S UPISOM (Toni 14.12.2026.).
//   crveno = radni dan bez upisa, ili otvorena prijava (OD bez DO / DO bez OD) na prošli dan
//   žuto   = premalo ili previše sati (radni dan: < 7 h ili > 10 h; vikend/praznik: samo > 10 h)
//   zeleno = upis je u redu
// Godišnji/bolovanje/plaćeni dopust/odjava, vikend i praznik se NIKAD ne boje crveno zbog praznine.
// Čista logika bez Reacta — da se može provjeriti i izvan preglednika.

export const PRAG_MALO = 7      // sati ispod kojih je radni dan „premalo"
export const PRAG_PUNO = 10     // sati iznad kojih je dan „previše"
const KODOVI_ODSUTNOST = ['GO', 'BO', 'PD', 'OD']

const iso = (g, m, d) => `${g}-${String(m).padStart(2, '0')}-${String(d).padStart(2, '0')}`
const isoDatum = (dt) => iso(dt.getFullYear(), dt.getMonth() + 1, dt.getDate())

// Uskrs (Gregorijanski kalendar, Meeus/Jones/Butcher).
function uskrs(g) {
  const a = g % 19, b = Math.floor(g / 100), c = g % 100
  const d = Math.floor(b / 4), e = b % 4
  const f = Math.floor((b + 8) / 25), gg = Math.floor((b - f + 1) / 3)
  const h = (19 * a + b - d - gg + 15) % 30
  const i = Math.floor(c / 4), k = c % 4
  const l = (32 + 2 * e + 2 * i - h - k) % 7
  const m = Math.floor((a + 11 * h + 22 * l) / 451)
  const mjesec = Math.floor((h + l - 7 * m + 114) / 31)
  const dan = ((h + l - 7 * m + 114) % 31) + 1
  return new Date(g, mjesec - 1, dan)
}

// Neradni dani u Hrvatskoj (državni praznici i blagdani) za godinu → skup 'YYYY-MM-DD'.
export function praznici(g) {
  const s = new Set([
    iso(g, 1, 1), iso(g, 1, 6), iso(g, 5, 1), iso(g, 5, 30), iso(g, 6, 22),
    iso(g, 8, 5), iso(g, 8, 15), iso(g, 11, 1), iso(g, 11, 18), iso(g, 12, 25), iso(g, 12, 26),
  ])
  const u = uskrs(g)
  s.add(isoDatum(u))                                                    // Uskrs
  s.add(isoDatum(new Date(u.getFullYear(), u.getMonth(), u.getDate() + 1)))    // Uskrsni ponedjeljak
  s.add(isoDatum(new Date(u.getFullYear(), u.getMonth(), u.getDate() + 60)))   // Tijelovo
  return s
}

const imaUpis = (d) => !!(d && (d.od || d.do || d.kod || (d.teren || 0) > 0))

// Raspon u kojem se „fali upis" uopće računa za radnika u mjesecu: od prvog upisa u mjesecu
// (prije njega radnik još nije počeo) do prve odjave (OD). Bez ijednog upisa → nema crvenila.
export function rasponRadnika(dani) {
  let pocetak = null, kraj = null
  for (const k of Object.keys(dani || {})) {
    const d = dani[k]
    if (!imaUpis(d)) continue
    if (pocetak === null || k < pocetak) pocetak = k
    if (d.kod === 'OD' && (kraj === null || k < kraj)) kraj = k
  }
  return { pocetak, kraj }
}

// sati = ukupno sati između OD i DO (već izračunato u ćeliji).
// ctx = { datum, danas, slobodan (vikend ili praznik), pocetak, kraj }
// Vraća { boja: '' | 'crveno' | 'zuto' | 'zeleno', razlog: '' | 'fali' | 'otvoreno' | 'malo' | 'puno' | 'ok' }
export function statusDana({ od, doo, kod, teren }, sati, ctx) {
  const nema = { boja: '', razlog: '' }
  if (KODOVI_ODSUTNOST.includes(kod || '')) return nema   // ima svoju boju (GO/BO/PD/OD)
  if (kod === 'TER') return { boja: 'zeleno', razlog: 'ok' }
  const prosli = ctx.datum < ctx.danas
  const imaOd = !!od, imaDo = !!doo
  if (!imaOd && !imaDo) {
    if ((teren || 0) > 0) return { boja: 'zeleno', razlog: 'ok' }
    const unutar = ctx.pocetak != null && ctx.datum >= ctx.pocetak && (ctx.kraj == null || ctx.datum < ctx.kraj)
    if (prosli && !ctx.slobodan && unutar) return { boja: 'crveno', razlog: 'fali' }
    return nema
  }
  if (imaOd !== imaDo) {
    // Danas OD bez DO = radnik je još na poslu; budući dan ne ocjenjujemo.
    if (ctx.datum >= ctx.danas && imaOd) return nema
    if (ctx.datum > ctx.danas) return nema
    return { boja: 'crveno', razlog: 'otvoreno' }
  }
  if (sati > PRAG_PUNO) return { boja: 'zuto', razlog: 'puno' }
  if (!ctx.slobodan && sati < PRAG_MALO) return { boja: 'zuto', razlog: 'malo' }
  return { boja: 'zeleno', razlog: 'ok' }
}
