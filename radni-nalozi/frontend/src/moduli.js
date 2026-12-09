// Katalog modula (kartica izbornika) za uređivanje dopuštenja po korisniku.
// `txt` je ključ prijevoda; `literal:true` znači da je `txt` već gotov tekst.
// Napomena: "/evidencija" (Radno vrijeme) se vodi posebno (samo Marina i Akshay),
// pa nije u ovom katalogu.
export const MODULI = [
  { key: '/plan', ikona: '📋', txt: 'tab.plan' },
  // 3D radiona s kamerama (07.12.2026.) — voditelj/poslovođa po zadanom; uz vlastiti popis kartica treba je dodijeliti.
  { key: '/radiona-3d', ikona: '🏭', txt: 'tab.radiona3d' },
  { key: '/izbornik', ikona: '🗂️', txt: 'tab.izbornik' },
  { key: '/vozila-u-radu', ikona: '🚚', txt: 'tab.vozilaURadu' },
  { key: '/nalozi', ikona: '🔧', txt: 'tab.nalozi' },
  { key: '/izasli', ikona: '🛣️', txt: 'tab.izasli' },
  { key: '/skladiste', ikona: '📦', txt: 'tab.skladiste' },
  { key: '/skladiste/dashboard', ikona: '📊', txt: 'skl.dashboard' },
  { key: '/zaduzenja', ikona: '🧾', txt: 'tab.zaduzenja' },
  { key: '/prikapcanje', ikona: '🔗', txt: 'tab.prikapcanje' },
  { key: '/vozaci', ikona: '🧑‍✈️', txt: 'tab.vozaci' },
  { key: '/radnici', ikona: '👷', txt: 'tab.radnici' },
  // Slobodni vozači — disponenti prijavljuju vozače bez kamiona / s kamionom na popravku.
  { key: '/slobodni-vozaci', ikona: '🧑‍✈️', txt: 'tab.slobodniVozaci' },
  // Alat radnika (#490) — koji je alat radnik zadužio i kada, sa slikom.
  { key: '/alat-radnika', ikona: '🧰', txt: 'tab.alatRadnika' },
  { key: '/pregledi', ikona: '🗓️', txt: 'tab.pregledi' },
  // 🛞 Michelin ugovor za gume po vozilu (08.12.2026., prebačeno iz Flota OS-a).
  { key: '/michelin', ikona: '🛞', txt: 'tab.michelin' },
  // 🛞 Evidencija guma (08.12.2026.) — Florijan (vulkanizer) zaprima i montira gume.
  { key: '/gume', ikona: '🛞', txt: 'Gume.tab' },
  { key: '/steta', ikona: '💥', txt: 'tab.steta' },
  { key: '/prijave', ikona: '📋', txt: 'tab.prijave' },
  { key: '/moja-radiona', ikona: '🛠️', txt: 'tab.mojaRadiona' },
  { key: '/moj-ucinak', ikona: '🏆', txt: 'tab.mojUcinak' },
  // Samostalni rad (npr. vulkanizer): radnik sam otvara posao i sam se prijavljuje (bez WhatsAppa).
  { key: '/samostalno', ikona: '🛞', txt: 'tab.mojRad' },
  // Imenik telefona (samo čitanje, iz Flota OS-a) — po zadanom samo vlasnik; ostalima se dodjeljuje ovdje.
  { key: '/imenik', ikona: '☎️', txt: 'tab.imenik' },
  // 🕒 Samo radno vrijeme — GLEDANJE (Toni 09.12.2026., Sofija — plaće). Korisnik s ovim modulom vidi
  // SAMO evidenciju radnog vremena (bez upisa) i Excel izvoz; backend mu sve ostalo odbija (403).
  { key: '/evidencija-citanje', ikona: '🕒', txt: 'tab.evidencijaCitanje' },
  // Valjci — ZASEBNA aplikacija za mjerenje kočnica (/valjci); ne dodaje karticu u izbornik portala.
  { key: '/valjci', ikona: '🛞', txt: 'tab.valjci' },
]

// Koji moduli su relevantni (vidljivi po zadanom) za koju ulogu — za prikaz u uređivaču.
export const MODULI_ULOGA = {
  voditelj: ['/radiona-3d', '/izbornik', '/vozila-u-radu', '/nalozi', '/izasli', '/skladiste', '/skladiste/dashboard', '/zaduzenja', '/prikapcanje', '/vozaci', '/slobodni-vozaci', '/alat-radnika', '/radnici', '/pregledi', '/michelin', '/gume', '/steta'],
  poslovodja: ['/radiona-3d', '/izbornik', '/vozila-u-radu', '/nalozi', '/skladiste', '/skladiste/dashboard', '/zaduzenja', '/prikapcanje', '/vozaci', '/slobodni-vozaci', '/alat-radnika', '/pregledi', '/michelin', '/gume'],
  skladistar: ['/skladiste', '/skladiste/dashboard'],
  radnik: ['/moja-radiona', '/moj-ucinak', '/nalozi', '/samostalno'],
  vozac: ['/prijave'],
}

export const MODUL_SAMO_EVIDENCIJA = '/evidencija-citanje'
export const jeSamoEvidencija = (k) => Array.isArray(k?.moduli) && k.moduli.includes(MODUL_SAMO_EVIDENCIJA)

export function moduliZaUlogu(uloga) {
  const keys = MODULI_ULOGA[uloga] || []
  return MODULI.filter((m) => keys.includes(m.key))
}
