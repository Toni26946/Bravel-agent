// Tanki HTTP klijent oko fetch-a — dodaje JWT i baznu adresu.
import { tBez, trenutniJezik as jezikAplikacije } from './i18n'

const BASE = import.meta.env.VITE_API_URL || ''
const trenutniJezikHr = () => jezikAplikacije() === 'hr'

export function getToken() {
  return localStorage.getItem('token')
}
export function setToken(t) {
  if (t) localStorage.setItem('token', t)
  else localStorage.removeItem('token')
}

export function medijUrl(putanja) {
  if (!putanja) return ''
  if (putanja.startsWith('http')) return putanja
  return BASE + putanja
}

// Filtri evidencije artikala → upit (prazni se izostavljaju); isti za popis i za Excel.
function upitEvArt(f = {}) {
  const p = new URLSearchParams()
  for (const k of ['status', 'gb', 'radnik', 'q', 'od', 'do']) if (f[k]) p.set(k, f[k])
  if (f.bezPrimki === false) p.set('bez_primki', '0')   // zadano: bez primki izuzetih osoba
  const s = p.toString()
  return s ? `?${s}` : ''
}

async function zahtjev(putanja, { method = 'GET', body, form, zaglavlja } = {}) {
  const headers = { ...(zaglavlja || {}) }
  const token = getToken()
  if (token) headers['Authorization'] = `Bearer ${token}`
  headers['X-Jezik'] = jezikAplikacije()   // poruke o greškama na jeziku korisnika (07.12.2026.)

  let telo
  if (form) {
    telo = form // FormData — browser sam postavlja Content-Type
  } else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    telo = JSON.stringify(body)
  }

  // keepalive: odgođeno brisanje (↶ Poništi) se pri zatvaranju kartice mora stići poslati.
  const res = await fetch(BASE + '/api' + putanja, { method, headers, body: telo, keepalive: method === 'DELETE' })
  if (res.status === 401) {
    setToken(null)
    // Aplikacija Valjci ima svoju prijavu — ostaje na /valjci.
    if (location.pathname.startsWith('/valjci')) location.reload()
    else if (!location.pathname.startsWith('/prijava')) location.href = '/prijava'
    throw new Error(tBez('api.sesijaIstekla'))
  }
  if (!res.ok) {
    let poruka = tBez('api.greska', { status: res.status })
    let detalj = null
    try {
      const j = await res.json()
      detalj = j.detail ?? null
      if (j.detail) poruka = typeof j.detail === 'string' ? j.detail
        : (j.detail.poruka || JSON.stringify(j.detail))
    } catch (e) { /* ignore */ }
    // status i detalj idu uz grešku (npr. 409 sukob vozača nosi popis sukoba)
    const greska = new Error(poruka)
    greska.status = res.status
    greska.detalj = detalj
    throw greska
  }
  if (res.status === 204) return null
  return res.json()
}

// Položaj mobitela {lat, lon, tocnost} → zaglavlje X-Polozaj (prazno kad položaja nema)
// voditelj gleda točno ono što vidi djelatnik (samo čitanje; poslužitelj to dopušta samo voditelju)
const pregledZag = (da) => (da ? { 'X-Pregled': 'djelatnik' } : {})
const polZag = (p) => (p && p.lat != null ? { 'X-Polozaj': `${p.lat},${p.lon},${Math.round(p.tocnost || 0)}` } : {})

export const api = {
  login: async (korisnicko_ime, lozinka) => {
    const fd = new URLSearchParams()
    fd.append('username', korisnicko_ime)
    fd.append('password', lozinka)
    const res = await fetch(BASE + '/api/auth/login', {
      method: 'POST',
      headers: { 'Content-Type': 'application/x-www-form-urlencoded', 'X-Jezik': jezikAplikacije() },
      body: fd,
    })
    if (!res.ok) {
      let poruka = tBez('api.prijavaNeuspjesna')
      try { const j = await res.json(); if (j.detail) poruka = j.detail } catch (e) {}
      throw new Error(poruka)
    }
    return res.json()
  },
  // Prijava preko Googlea (18.12.2026.): client ID za gumb (prazno = gumba nema) i zamjena
  // Googleove potvrde za naš token. Greška nosi `status` (403 = adresa nije na popisu korisnika).
  googlePostavke: () => fetch(BASE + '/api/auth/google-postavke').then((r) => (r.ok ? r.json() : {})),
  loginGoogle: async (credential) => {
    const res = await fetch(BASE + '/api/auth/google', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Jezik': jezikAplikacije() },
      body: JSON.stringify({ credential }),
    })
    if (!res.ok) {
      let poruka = ''
      try { const j = await res.json(); if (typeof j.detail === 'string') poruka = j.detail } catch (e) {}
      const greska = new Error(poruka)
      greska.status = res.status
      throw greska
    }
    return res.json()
  },
  me: () => zahtjev('/auth/me'),
  // samo DEMO build: ulaz bez lozinke kao demo korisnik odabrane uloge (na živom portalu ruta ne postoji)
  demoUlaz: (uloga) => zahtjev('/auth/demo-ulaz', { method: 'POST', body: { uloga } }),
  // 🗺 Karta radione (07.12.2026.) — pozicije bez novca + prozorčić kamiona
  karta: () => zahtjev('/karta'),
  kartaVozilo: (gb) => zahtjev(`/karta/vozilo/${encodeURIComponent(gb)}`),
  kartaGoogleSesija: () => zahtjev('/karta/google-sesija'),
  kartaGooglePotrosnja: (n) => zahtjev('/karta/google-potrosnja', { method: 'POST', body: { n } }),
  // Jezik aplikacije → server (na njemu idu i push/WhatsApp obavijesti, 07.12.2026.)
  postaviJezik: (jezik) => zahtjev('/auth/jezik', { method: 'POST', body: { jezik } }),
  prvaLozinka: (nova_lozinka) => zahtjev('/auth/prva-lozinka', { method: 'POST', body: { nova_lozinka } }),
  promijeniLozinku: (stara_lozinka, nova_lozinka) =>
    zahtjev('/auth/promijeni-lozinku', { method: 'POST', body: { stara_lozinka, nova_lozinka } }),

  // Vozila
  vozila: () => zahtjev('/vozila'),
  vozilo: (id) => zahtjev(`/vozila/${id}`),
  kreirajVozilo: (b) => zahtjev('/vozila', { method: 'POST', body: b }),
  uvozVozila: (tekst) => zahtjev('/vozila/uvoz', { method: 'POST', body: { tekst } }),
  postaviSlikuVozila: (id, fd) => zahtjev(`/vozila/${id}/slika`, { method: 'POST', form: fd }),
  obrisiSlikuVozila: (id) => zahtjev(`/vozila/${id}/slika`, { method: 'DELETE' }),

  // Povijest zamjene dijelova (po kamionu)
  povijestDijelova: (voziloId) => zahtjev(`/vozila/${voziloId}/dijelovi`),
  dodajZamjenuDijela: (voziloId, b) => zahtjev(`/vozila/${voziloId}/dijelovi`, { method: 'POST', body: b }),
  obrisiZamjenuDijela: (voziloId, id) => zahtjev(`/vozila/${voziloId}/dijelovi/${id}`, { method: 'DELETE' }),
  pretraziDijelove: (q) => zahtjev('/dijelovi/pretraga?q=' + encodeURIComponent(q || '')),
  povijestRada: (voziloId) => zahtjev(`/vozila/${voziloId}/povijest-rada`),

  // Korisnici
  korisnici: (uloga) => zahtjev('/korisnici' + (uloga ? `?uloga=${uloga}` : '')),
  kreirajKorisnika: (b) => zahtjev('/korisnici', { method: 'POST', body: b }),
  uvozKorisnika: (tekst, uloga = 'radnik') =>
    zahtjev('/korisnici/uvoz', { method: 'POST', body: { tekst, uloga } }),
  azurirajKorisnika: (id, b) => zahtjev(`/korisnici/${id}`, { method: 'PATCH', body: b }),
  lozinkeKorisnika: () => zahtjev('/korisnici/lozinke'),   // samo vlasnik: {id: lozinka|null}
  googleAdrese: () => zahtjev('/korisnici/google'),        // samo voditelj: {ukljuceno, adrese: {id: gmail}}
  postaviOdsutnost: (id, b) => zahtjev(`/korisnici/${id}/odsutnost`, { method: 'PATCH', body: b }),

  // Prijave
  prijave: () => zahtjev('/prijave'),
  prijava: (id) => zahtjev(`/prijave/${id}`),
  kreirajPrijavu: (fd) => zahtjev('/prijave', { method: 'POST', form: fd }),
  prijavaStatus: (id, status) => zahtjev(`/prijave/${id}/status`, { method: 'PATCH', body: { status } }),

  // Nalozi
  nalozi: (status) => zahtjev('/nalozi' + (status ? `?status=${status}` : '')),
  nadzor: () => zahtjev('/nalozi/nadzor'),
  izasli: () => zahtjev('/nalozi/izasli'),
  izasliObavijest: () => zahtjev('/nalozi/izasli/obavijesti', { method: 'POST' }),
  nezaduzena: () => zahtjev('/nalozi/nezaduzena'),
  nezaduzenaDijagnostika: () => zahtjev('/nalozi/nezaduzena/dijagnostika'),
  zadnjiVozaci: () => zahtjev('/vozila/zadnji-vozaci'),
  povijestVozaca: ({ gb, vozac }) => zahtjev('/vozila/povijest-vozaca?' + new URLSearchParams(gb ? { gb } : { vozac })),
  povijestRadnika: (radnik = '', dana = 0) => zahtjev('/vozila/povijest-radnika?' + new URLSearchParams(dana ? { radnik, dana } : { radnik })),
  vozilaRegistar: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString()
    return zahtjev('/vozila/registar' + (q ? `?${q}` : ''))
  },
  postaviStatusVozila: (gb, b) => zahtjev(`/vozila/registar/${encodeURIComponent(gb)}`, { method: 'PATCH', body: b }),
  vratiNaMobilisis: (gb) => zahtjev(`/vozila/registar/${encodeURIComponent(gb)}`, { method: 'PATCH', body: { rucno: false } }),
  urediPodatkeVozila: (gb, b) => zahtjev(`/vozila/registar/${encodeURIComponent(gb)}/podaci`, { method: 'PATCH', body: b }),
  uvozRegistar: (tekst) => zahtjev('/vozila/registar/uvoz', { method: 'POST', body: { tekst } }),
  novoVozilo: (b) => zahtjev('/vozila/novo', { method: 'POST', body: b }),
  provjeriGb: (gb) => zahtjev('/vozila/novo/provjera?gb=' + encodeURIComponent(gb)),
  spremneSlepe: () => zahtjev('/vozila/spremne'),
  prikljucna: () => zahtjev('/vozila/prikljucna'),
  paznja: () => zahtjev('/paznja'),
  zabiljeziPrikapcanje: (b) => zahtjev('/vozila/prikapcanje', { method: 'POST', body: b }),
  dnevnikPrikapcanja: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)).toString()
    return zahtjev('/vozila/prikapcanje' + (q ? `?${q}` : ''))
  },
  prikapcanjeTrenutno: () => zahtjev('/vozila/prikapcanje/trenutno'),
  // Vozač na kamionu — padajući izbornik (sprema u Flota OS, 08.12.2026.)
  vozaciIzbor: () => zahtjev('/vozila/vozaci-izbor'),
  urediVozacaKamiona: (b) => zahtjev('/vozila/vozac-kamiona', { method: 'PUT', body: b }),
  provjeriZaduzenja: () => zahtjev('/vozila/provjeri-zaduzenja'),
  provjeriZaduzenjaIshod: (b) => zahtjev('/vozila/provjeri-zaduzenja/ishod', { method: 'POST', body: b }),
  // 📱 Pitaj vozača za broj na kojem ima WhatsApp (kartica na Prikapčanju) → Flotin Imenik
  pitajBroj: () => zahtjev('/vozila/pitaj-broj'),
  // 🚚 „Vozilo je napustilo radionu" — skočni prozor zadnjem radniku operacije (#1017)
  izlazakObavijesti: () => zahtjev('/flota/izlazak-obavijesti'),
  izlazakZatvori: (id) => zahtjev(`/flota/izlazak-obavijesti/${id}/zatvori`, { method: 'POST' }),
  pitajBrojUpisi: (b) => zahtjev('/vozila/pitaj-broj', { method: 'POST', body: b }),
  pitajVozacaOdgovori: (b) => zahtjev('/vozila/pitaj-vozaca', { method: 'POST', body: b }),
  servisi: () => zahtjev('/vozila/servisi'),
  servisiUvoz: (stavke) => zahtjev('/vozila/servisi/uvoz', { method: 'POST', body: stavke }),
  servisiKmUvoz: (stavke) => zahtjev('/vozila/servisi/km-uvoz', { method: 'POST', body: stavke }),
  servisVozila: (gb) => zahtjev(`/vozila/servisi/vozilo/${encodeURIComponent(gb)}`),
  servisiUredi: (gb, b) => zahtjev(`/vozila/servisi/${encodeURIComponent(gb)}`, { method: 'PATCH', body: b }),
  pregledi: (odjavljena = false) => zahtjev('/vozila/pregledi' + (odjavljena ? '?odjavljena=true' : '')),
  odjaviVozilo: (gb, odjavljeno = true) => zahtjev(`/vozila/pregledi/${encodeURIComponent(gb)}/odjava`, { method: 'POST', body: { odjavljeno } }),
  pregledVozila: (gb) => zahtjev(`/vozila/pregledi/vozilo/${encodeURIComponent(gb)}`),
  urediPregled: (gb, b) => zahtjev(`/vozila/pregledi/${encodeURIComponent(gb)}`, { method: 'PATCH', body: b }),
  povijestPregleda: (gb) => zahtjev(`/vozila/pregledi/${encodeURIComponent(gb)}/povijest`),
  // 🛞 Michelin ugovor (od 08.12.2026. glavni izvor RN, Vozila → Michelin ugovor)
  michelin: () => zahtjev('/vozila/michelin'),
  urediMichelin: (gb, b) => zahtjev(`/vozila/michelin/${encodeURIComponent(gb)}`, { method: 'PUT', body: b }),
  michelinIzPregleda: (gb, ugovor) => zahtjev(`/vozila/pregledi/${encodeURIComponent(gb)}/michelin`, { method: 'PATCH', body: { ugovor } }),
  povijestMichelin: (gb) => zahtjev(`/vozila/michelin/${encodeURIComponent(gb)}/povijest`),
  // 🛞 Evidencija guma (08.12.2026., Vozila → Gume)
  gume: (p = {}) => zahtjev('/gume?' + new URLSearchParams(Object.entries(p).filter(([, v]) => v))),
  guma: (id) => zahtjev(`/gume/stavka/${id}`),
  unesiGume: (gume) => zahtjev('/gume', { method: 'POST', body: { gume } }),
  urediGumu: (id, b) => zahtjev(`/gume/${id}`, { method: 'PUT', body: b }),
  obrisiGumu: (id) => zahtjev(`/gume/${id}`, { method: 'DELETE' }),
  montirajGumu: (id, b) => zahtjev(`/gume/${id}/montiraj`, { method: 'POST', body: b }),
  skiniGumu: (id, b) => zahtjev(`/gume/${id}/skini`, { method: 'POST', body: b }),
  mjeriGumu: (id, b) => zahtjev(`/gume/${id}/mjerenje`, { method: 'POST', body: b }),
  gumeVozilo: (gb) => zahtjev(`/gume/vozilo/${encodeURIComponent(gb)}`),
  gumeShema: (gb, b) => zahtjev(`/gume/vozilo/${encodeURIComponent(gb)}/shema`, { method: 'PUT', body: b }),
  gumaFoto: (file) => { const fd = new FormData(); fd.append('slika', file); return zahtjev('/gume/foto', { method: 'POST', form: fd }) },
  procitajGume: (fotke) => zahtjev('/gume/procitaj', { method: 'POST', body: { fotke } }),
  gumePrimke: (q) => zahtjev('/gume/primke' + (q ? '?q=' + encodeURIComponent(q) : '')),
  // 🛞 Gume uz vozilo (18.12.2026.): položaj mobitela ide u zaglavlju (GET) ili u tijelu, nikad u adresi
  gumeNacin: () => zahtjev('/gume/nacin'),
  gumeBlizu: (pol, pregled) => zahtjev('/gume/blizu', { zaglavlja: { ...polZag(pol), ...pregledZag(pregled) } }),
  gumeSvaVozila: (q) => zahtjev('/gume/vozila' + (q ? '?q=' + encodeURIComponent(q) : '')),
  gumeVoziloUz: (gb, pol, pregled) => zahtjev(`/gume/vozilo/${encodeURIComponent(gb)}`, { zaglavlja: { ...polZag(pol), ...pregledZag(pregled) } }),
  zamijeniGumu: (gb, b) => zahtjev(`/gume/vozilo/${encodeURIComponent(gb)}/zamijeni`, { method: 'POST', body: b }),
  ponistiGume: (radnja) => zahtjev(`/gume/radnja/${encodeURIComponent(radnja)}/ponisti`, { method: 'POST' }),
  gumePostavke: () => zahtjev('/gume/postavke'),
  spremiGumePostavke: (b) => zahtjev('/gume/postavke/spremi', { method: 'PUT', body: b }),
  parkinzi: () => zahtjev('/vozila/parkinzi'),
  dodajParking: (naziv) => zahtjev('/vozila/parkinzi', { method: 'POST', body: { naziv } }),
  obrisiParking: (id) => zahtjev(`/vozila/parkinzi/${id}`, { method: 'DELETE' }),
  parkiranje: () => zahtjev('/nalozi/parkiranje'),
  parkingLokacija: (id, lokacija) => zahtjev(`/nalozi/${id}/parking`, { method: 'POST', body: { lokacija } }),
  parkingOtvoreno: (id) => zahtjev(`/nalozi/${id}/parking/otvoreno`, { method: 'POST' }),
  nalog: (id) => zahtjev(`/nalozi/${id}`),
  nalogLokacija: (id) => zahtjev(`/nalozi/${id}/lokacija`),
  izdatnice: (nalogId) => zahtjev(`/nalozi/${nalogId}/izdatnice`),
  dodajIzdatnicu: (nalogId, b) => zahtjev(`/nalozi/${nalogId}/izdatnice`, { method: 'POST', body: b }),
  obrisiIzdatnicu: (nalogId, id) => zahtjev(`/nalozi/${nalogId}/izdatnice/${id}`, { method: 'DELETE' }),
  tipIzdatnice: (nalogId, id, tip) => zahtjev(`/nalozi/${nalogId}/izdatnice/${id}`, { method: 'PATCH', body: { tip } }),
  predvideniDijelovi: (nalogId) => zahtjev(`/nalozi/${nalogId}/predvideni-dijelovi`),
  ugradiDio: (nalogId, b) => zahtjev(`/nalozi/${nalogId}/ugradi`, { method: 'POST', body: b }),
  skladisniDijelovi: (nalogId) => zahtjev(`/nalozi/${nalogId}/skladisni-dijelovi`),
  // Narudžbe (dijelovi za naručiti) — unos iz naloga + skupni popis za skladištara
  narudzbeNaloga: (nalogId) => zahtjev(`/narudzbe/nalog/${nalogId}`),
  dodajNarudzbu: (nalogId, b) => zahtjev(`/narudzbe/nalog/${nalogId}`, { method: 'POST', body: b }),
  novaNarudzba: (b) => zahtjev('/narudzbe', { method: 'POST', body: b }),   // s Nabave: { gb | zadatak_id, naziv, … }
  obrisiNarudzbu: (id) => zahtjev(`/narudzbe/${id}`, { method: 'DELETE' }),
  narudzbaFoto: (fd) => zahtjev('/narudzbe/foto', { method: 'POST', form: fd }),
  narudzbe: (status) => zahtjev(`/narudzbe${status ? `?status=${status}` : ''}`),
  narudzbaStatus: (id, status) => zahtjev(`/narudzbe/${id}/status`, { method: 'POST', body: { status } }),
  narudzbaSaSkladista: (id, kolicina) => zahtjev(`/narudzbe/${id}/sa-skladista`, { method: 'POST', body: { kolicina } }),
  // Tok dijelova (15.12.2026.): dio koji je na stanju skladištar izdaje jednim klikom → izdatnica na nalogu
  izdajNarudzbu: (id) => zahtjev(`/narudzbe/${id}/izdaj`, { method: 'POST' }),
  dijeloviPoVozilu: () => zahtjev('/primke/dijelovi-po-vozilu'),   // koji dio na koje vozilo (po kataloškom broju)
  // Ponude za dijelove „za naručiti" (15.12.2026.): najjeftinija se potvrđuje jednim klikom.
  // Upit dobavljačima je samo tekst za kopiranje — ništa se ne šalje.
  ponude: () => zahtjev('/ponude'),
  dodajPonudu: (nid, p) => zahtjev(`/ponude/narudzba/${nid}`, { method: 'POST', body: p }),
  obrisiPonudu: (pid) => zahtjev(`/ponude/${pid}`, { method: 'DELETE' }),
  potvrdiPonudu: (pid) => zahtjev(`/ponude/${pid}/potvrdi`, { method: 'POST' }),
  // Za naručiti po dobavljaču: dobavljač dijela, adresa dobavljača, oznaka upit-poslan (program ne šalje sam)
  poDobavljacu: () => zahtjev('/ponude/po-dobavljacu'),
  dobavljacEmail: (b) => zahtjev('/ponude/dobavljac-email', { method: 'PUT', body: b }),
  dobavljacDijela: (nid, b) => zahtjev(`/ponude/narudzba/${nid}/dobavljac`, { method: 'POST', body: b }),
  upitPoslan: (b) => zahtjev('/ponude/upit-poslan', { method: 'POST', body: b }),
  upitDobavljacima: (p = {}) => zahtjev('/ponude/upit?' + new URLSearchParams(Object.fromEntries(Object.entries(p).filter(([, v]) => v != null && v !== ''))).toString()),
  uvozPonudaPregled: (tekst) => zahtjev('/ponude/uvoz-pregled', { method: 'POST', body: { tekst } }),
  uvozPonuda: (p) => zahtjev('/ponude/uvoz', { method: 'POST', body: p }),
  // Brza narudžba skladištara (07.12.2026.): dobavljač, način (tel/mail/wa/web), rok, stavke za GB/skladište
  brzaNarudzba: (b) => zahtjev('/narudzbe/brza', { method: 'POST', body: b }),
  naruciZaSkladiste: (b) => zahtjev('/narudzbe/za-skladiste', { method: 'POST', body: b }),
  zalihaPrijedlog: () => zahtjev('/narudzbe/za-skladiste/prijedlog'),
  zalihaDrzimo: (b) => zahtjev('/narudzbe/za-skladiste/drzimo', { method: 'PUT', body: b }),
  narudzbaNaruceno: (id, b) => zahtjev(`/narudzbe/${id}/naruceno`, { method: 'POST', body: b }),
  procitajNarudzbu: (b) => zahtjev('/narudzbe/procitaj', { method: 'POST', body: b }),   // { tekst, fotke } → AI stavke
  // {gb, zadatak_id, operacija_id, opis} — bez posla i GB-a = najčešće za skladište
  prijedloziNarudzbe: (p = {}) => zahtjev('/narudzbe/prijedlozi?' + new URLSearchParams(
    Object.entries(p).filter(([, v]) => v !== null && v !== undefined && v !== '')).toString()),
  // Stanje dijela: {sifra, kataloski, naziv, nalog_id, kolicina} → stanje, polica, naručeno, rezervirano,
  // slobodno + cijena, pravilo slike i podjela količine (sa_skladista / naruciti) — tok dijelova 15.12.2026.
  stanjeDijela: (p = {}) => zahtjev('/narudzbe/stanje-dijela?' + new URLSearchParams(
    Object.entries(p).filter(([, v]) => v !== null && v !== undefined && v !== '')).toString()),
  operacijeVozila: (gb) => zahtjev(`/narudzbe/operacije?gb=${encodeURIComponent(gb)}`),
  artikliZaNarudzbu: (q = '') => zahtjev(`/narudzbe/artikli?q=${encodeURIComponent(q)}`),
  prijedlogSpajanja: (b) => zahtjev('/narudzbe/prijedlog-spajanja', { method: 'POST', body: b }),
  kreirajNalog: (b) => zahtjev('/nalozi', { method: 'POST', body: b }),
  azurirajNalog: (id, b) => zahtjev(`/nalozi/${id}`, { method: 'PATCH', body: b }),
  obrisiNalog: (id) => zahtjev(`/nalozi/${id}`, { method: 'DELETE' }),
  glasovniParse: (tekst, kategorije, voditelji, vozaci, radnici) =>
    zahtjev('/nalozi/glasovni-parse', { method: 'POST', body: { tekst, kategorije, voditelji, vozaci, radnici } }),
  nalogStatus: (id, status, napomena) => zahtjev(`/nalozi/${id}/status`, { method: 'PATCH', body: { status, napomena } }),
  dodjele: (id, radnici_ids) => zahtjev(`/nalozi/${id}/dodjele`, { method: 'PUT', body: { radnici_ids } }),
  dodajSate: (id, b) => zahtjev(`/nalozi/${id}/sati`, { method: 'POST', body: b }),
  obrisiSat: (id, sid) => zahtjev(`/nalozi/${id}/sati/${sid}`, { method: 'DELETE' }),
  dodajDio: (id, b) => zahtjev(`/nalozi/${id}/dijelovi`, { method: 'POST', body: b }),
  obrisiDio: (id, did) => zahtjev(`/nalozi/${id}/dijelovi/${did}`, { method: 'DELETE' }),
  dodajFoto: (id, fd) => zahtjev(`/nalozi/${id}/fotografije`, { method: 'POST', form: fd }),
  obrisiFoto: (id, fid) => zahtjev(`/nalozi/${id}/fotografije/${fid}`, { method: 'DELETE' }),

  // Operacije i zadaci
  // Nazivi operacija već korištenih na nalozima (WhatsApp #1016) — nude se u pretrazi
  kategorijeKoristene: () => zahtjev('/nalozi/kategorije'),
  dodajOperaciju: (id, kategorija, zadaci = []) =>
    zahtjev(`/nalozi/${id}/operacije`, { method: 'POST', body: { kategorija, zadaci } }),
  obrisiOperaciju: (id, opId) => zahtjev(`/nalozi/${id}/operacije/${opId}`, { method: 'DELETE' }),
  azurirajOperaciju: (id, opId, izmjene) => zahtjev(`/nalozi/${id}/operacije/${opId}`, { method: 'PATCH', body: izmjene }),
  dodajZadatak: (id, opId, opis) =>
    zahtjev(`/nalozi/${id}/operacije/${opId}/zadaci`, { method: 'POST', body: { opis } }),
  azurirajZadatak: (id, zadatakId, izmjene) =>
    zahtjev(`/nalozi/${id}/zadaci/${zadatakId}`, { method: 'PATCH', body: izmjene }),
  zadatakMjerac: (id, zadatakId, akcija) =>
    zahtjev(`/nalozi/${id}/zadaci/${zadatakId}/mjerac`, { method: 'POST', body: { akcija } }),
  // radnikId (opcijski) = odjavi samo tog radnika, kolega radi dalje (#855)
  odjavaZadatak: (id, zadatakId, radnikId) =>
    zahtjev(`/nalozi/${id}/zadaci/${zadatakId}/odjava` + (radnikId ? `?radnik_id=${radnikId}` : ''), { method: 'POST' }),
  obrisiZadatak: (id, zadatakId) => zahtjev(`/nalozi/${id}/zadaci/${zadatakId}`, { method: 'DELETE' }),
  // 📺 Upute iz videa (YouTube link uz zadatak)
  videoUpute: (zadatakId) => zahtjev(`/video-upute/zadatak/${zadatakId}`),
  videoUputePostavi: (zadatakId, url) => zahtjev(`/video-upute/zadatak/${zadatakId}`, { method: 'POST', body: { url } }),
  videoUputeNadji: (zadatakId) => zahtjev(`/video-upute/zadatak/${zadatakId}/nadji`, { method: 'POST' }),
  videoUputeObrisi:(zadatakId) => zahtjev(`/video-upute/zadatak/${zadatakId}`, { method: 'DELETE' }),

  // Samostalni rad (npr. vulkanizer): sam otvara posao i sam se prijavljuje
  samostalno: (kao) => zahtjev('/samostalno' + (kao ? `?kao=${kao}` : '')),
  samostalnoPosao: (gb, opis) => zahtjev('/samostalno/posao', { method: 'POST', body: { gb, opis } }),
  samostalnoAkcija: (zid, akcija) => zahtjev(`/samostalno/${zid}/${akcija}`, { method: 'POST' }),

  // Moja radiona (radnik vidi svoje operacije iz plana)
  planMoje: () => zahtjev('/plan/moje'),
  planPrioDodaj: (nalogId) => zahtjev('/plan/prioriteti/dodaj', { method: 'POST', body: { nalog_id: nalogId } }),
  // Dodjela radnika na zadatak — isto kao u Planu (bez mjerača; WhatsApp #601).
  planDodijeli: (zid, radniciIds) => zahtjev(`/plan/zadatak/${zid}/dodijeli`, { method: 'POST', body: { radnici_ids: radniciIds } }),
  planPotvrdi: (zid) => zahtjev(`/plan/zadatak/${zid}/potvrdi`, { method: 'POST' }),
  planPrekini: (zid, razlog) => zahtjev(`/plan/zadatak/${zid}/prekini`, { method: 'POST', body: { razlog } }),

  // Zaduženje kamiona i prikolice (primopredajni obrazac)
  zaduzenja: () => zahtjev('/zaduzenja'),
  zaduzenje: (id) => zahtjev(`/zaduzenja/${id}`),
  zaduzenjePredlozak: () => zahtjev('/zaduzenja/predlozak'),
  zaduzenjeVozaci: () => zahtjev('/zaduzenja/vozaci'),

  // Šifrarnik vozača
  // Slobodni vozači (disponenti: vozači bez kamiona / kamion na popravku)
  slobodniVozaci: (sve) => zahtjev('/slobodni-vozaci' + (sve ? '?sve=true' : '')),
  dodajSlobodnogVozaca: (b) => zahtjev('/slobodni-vozaci', { method: 'POST', body: b }),
  urediSlobodnogVozaca: (id, b) => zahtjev(`/slobodni-vozaci/${id}`, { method: 'PUT', body: b }),
  zatvoriSlobodnogVozaca: (id) => zahtjev(`/slobodni-vozaci/${id}/zatvori`, { method: 'POST' }),
  // Alat radnika (#490): što je radnik zadužio, kada, sa slikom
  alatRadnici: () => zahtjev('/alat-radnika/radnici'),
  alatRadnika: (radnikId, sve) => zahtjev(`/alat-radnika?radnik_id=${radnikId}` + (sve ? '&sve=true' : '')),
  zaduziAlat: (fd) => zahtjev('/alat-radnika', { method: 'POST', form: fd }),
  slikaAlata: (id, fd) => zahtjev(`/alat-radnika/${id}/slika`, { method: 'POST', form: fd }),
  razduziAlat: (id) => zahtjev(`/alat-radnika/${id}/razduzi`, { method: 'POST', form: new FormData() }),
  ponistiRazduzenjeAlata: (id) => zahtjev(`/alat-radnika/${id}/ponisti-razduzenje`, { method: 'POST' }),
  // Specijalni alat — privremeno zaduživanje (#539)
  specijalniAlat: (svi) => zahtjev('/specijalni-alat' + (svi ? '?svi=true' : '')),
  dodajSpecijalniAlat: (fd) => zahtjev('/specijalni-alat', { method: 'POST', form: fd }),
  urediSpecijalniAlat: (id, fd) => zahtjev(`/specijalni-alat/${id}`, { method: 'PUT', form: fd }),
  slikaSpecijalnogAlata: (id, fd) => zahtjev(`/specijalni-alat/${id}/slika`, { method: 'POST', form: fd }),
  uzmiSpecijalniAlat: (id, radnikId) => { const fd = new FormData(); fd.append('radnik_id', String(radnikId)); return zahtjev(`/specijalni-alat/${id}/uzmi`, { method: 'POST', form: fd }) },
  vratiSpecijalniAlat: (id) => zahtjev(`/specijalni-alat/${id}/vrati`, { method: 'POST' }),
  povijestSpecijalnogAlata: (id) => zahtjev(`/specijalni-alat/${id}/povijest`),
  makniSpecijalniAlat: (id) => zahtjev(`/specijalni-alat/${id}/makni`, { method: 'POST' }),
  vratiNaPopisSpecijalniAlat: (id) => zahtjev(`/specijalni-alat/${id}/vrati-na-popis`, { method: 'POST' }),
  // Alat radione — svakodnevni alat + popravci (#720)
  alatRadione: (svi) => zahtjev('/alat-radione' + (svi ? '?svi=true' : '')),
  dodajAlatRadione: (fd) => zahtjev('/alat-radione', { method: 'POST', form: fd }),
  urediAlatRadione: (id, fd) => zahtjev(`/alat-radione/${id}`, { method: 'PUT', form: fd }),
  slikaAlataRadione: (id, fd) => zahtjev(`/alat-radione/${id}/slika`, { method: 'POST', form: fd }),
  alatRadioneNaPopravak: (id, fd) => zahtjev(`/alat-radione/${id}/popravak`, { method: 'POST', form: fd }),
  alatRadionePopravljeno: (id, fd) => zahtjev(`/alat-radione/${id}/popravljeno`, { method: 'POST', form: fd }),
  popravciAlataRadione: (id) => zahtjev(`/alat-radione/${id}/popravci`),
  makniAlatRadione: (id) => zahtjev(`/alat-radione/${id}/makni`, { method: 'POST' }),
  vratiNaPopisAlatRadione: (id) => zahtjev(`/alat-radione/${id}/vrati-na-popis`, { method: 'POST' }),
  vozaci: (aktivni) => zahtjev('/vozaci' + (aktivni ? '?aktivni=true' : '')),
  dodajVozaca: (b) => zahtjev('/vozaci', { method: 'POST', body: b }),
  azurirajVozaca: (id, b) => zahtjev(`/vozaci/${id}`, { method: 'PATCH', body: b }),
  obrisiVozaca: (id) => zahtjev(`/vozaci/${id}`, { method: 'DELETE' }),
  kreirajZaduzenje: (b) => zahtjev('/zaduzenja', { method: 'POST', body: b }),
  azurirajZaduzenje: (id, b) => zahtjev(`/zaduzenja/${id}`, { method: 'PATCH', body: b }),
  obrisiZaduzenje: (id) => zahtjev(`/zaduzenja/${id}`, { method: 'DELETE' }),
  razduziZaduzenje: (id) => zahtjev(`/zaduzenja/${id}/razduzenje`, { method: 'POST' }),

  // AI Poslovođa (norme, postavke, učinak)
  norme: () => zahtjev('/poslovodja/norme'),
  azurirajNormu: (id, b) => zahtjev(`/poslovodja/norme/${id}`, { method: 'PATCH', body: b }),
  preracunajNorme: () => zahtjev('/poslovodja/norme/preracunaj', { method: 'POST' }),
  poslovodjaPostavke: () => zahtjev('/poslovodja/postavke'),
  azurirajPoslovodjaPostavke: (b) => zahtjev('/poslovodja/postavke', { method: 'PATCH', body: b }),
  ucinak: (dana = 30) => zahtjev(`/poslovodja/ucinak?dana=${dana}`),
  obracunInfo: () => zahtjev('/poslovodja/obracun-info'),
  rekalibriraj: () => zahtjev('/poslovodja/rekalibriraj', { method: 'POST' }),
  ljestvica: (dana = 7) => zahtjev(`/ucinak/ljestvica?dana=${dana}`),
  mojUcinak: (dana = 7) => zahtjev(`/ucinak/moj?dana=${dana}`),
  sumnjivoBrzi: (dana = 1, prag = 120) => zahtjev(`/ucinak/sumnjivo-brzi?dana=${dana}&prag_sek=${prag}`),
  klikBonus: (dana = 30) => zahtjev(`/ucinak/klik-bonus?dana=${dana}`),
  klikPostavke: (izmjene) => zahtjev('/ucinak/klik-postavke', { method: 'POST', body: izmjene }),

  // Integracije (vlasnik) — APROSS / Zagreb Data
  gpsUredaji: () => zahtjev('/integracije/gps-uredaji'),
  cartecUredjaji: () => zahtjev('/cartec/uredjaji'),
  cartecOdobri: (id, odobren) => zahtjev(`/cartec/uredjaji/${id}`, { method: 'POST', body: { odobren } }),
  cartecObrisi: (id) => zahtjev(`/cartec/uredjaji/${id}`, { method: 'DELETE' }),
  testoviKocnica: ({ status = '', nalogId = '', gb = '' } = {}) => {
    const q = new URLSearchParams()
    if (status) q.set('status', status)
    if (nalogId) q.set('nalog_id', nalogId)
    if (gb) q.set('gb', gb)
    return zahtjev(`/cartec/testovi?${q.toString()}`)
  },
  cartecNaloziZaGb: (gb) => zahtjev(`/cartec/otvoreni-nalozi?gb=${encodeURIComponent(gb)}`),
  testKocnicaVezi:(id, nalogId) => zahtjev(`/cartec/testovi/${id}/vezi`, { method: 'POST', body: { nalog_id: nalogId } }),
  testKocnicaPoveznica: (id) => zahtjev(`/cartec/testovi/${id}/poveznica`),
  lozinkaPoveznica: (oznaka) => zahtjev(`/auth/lozinka/${encodeURIComponent(oznaka)}`),
  lozinkaPostavi: (oznaka, lozinka) => zahtjev(`/auth/lozinka/${encodeURIComponent(oznaka)}`, { method: 'POST', body: { lozinka } }),
  kocniceJavno: (oznaka) => zahtjev(`/cartec/javno/${encodeURIComponent(oznaka)}`),
  kocniceJavnoGb: (oznaka, gb, nalogId) => zahtjev(`/cartec/javno/${encodeURIComponent(oznaka)}/gb`, { method: 'POST', body: { gb, nalog_id: nalogId || null } }),
  testKocnicaNaWhatsapp: (id) => zahtjev(`/cartec/testovi/${id}/posalji-wa`, { method: 'POST' }),
  valjciUpozorenja: () => zahtjev('/cartec/upozorenja'),
  // Valjci — mjerenje kočnica preko mobitela
  valjciAktivna: () => zahtjev('/valjci/aktivna'),
  valjciNova: (podaci) => zahtjev('/valjci/sesija', { method: 'POST', body: podaci }),
  valjciSesija: (id) => zahtjev(`/valjci/sesija/${id}`),
  valjciOdabir: (id, odabir) => zahtjev(`/valjci/sesija/${id}/odabir`, { method: 'POST', body: odabir }),
  valjciZavrsi: (id) => zahtjev(`/valjci/sesija/${id}/zavrsi`, { method: 'POST' }),
  valjciOdustani: (id) => zahtjev(`/valjci/sesija/${id}/odustani`, { method: 'POST' }),
  kocniceJavnoPonisti: (oznaka) => zahtjev(`/cartec/javno/${encodeURIComponent(oznaka)}/ponisti`, { method: 'POST' }),
  gpsPoveziUredaj: (b) => zahtjev('/integracije/gps-uredaji', { method: 'POST', body: b }),
  arossStanje: () => zahtjev('/integracije/aross'),
  arossSpremi: (b) => zahtjev('/integracije/aross', { method: 'POST', body: b }),
  arossTest: () => zahtjev('/integracije/aross/test', { method: 'POST' }),
  arossZalihe: ({ nule = 0, osvjezi = 0 } = {}) => zahtjev(`/integracije/aross/zalihe?nule=${nule}&osvjezi=${osvjezi}`),
  arossSkladistaPopis: () => zahtjev('/integracije/aross/skladista'),
  arossPartneri: (q = '') => zahtjev(`/integracije/aross/partneri?q=${encodeURIComponent(q)}`),
  arossPartnerUskladi: (naziv = '') => zahtjev(`/integracije/aross/partneri/uskladi?naziv=${encodeURIComponent(naziv)}`),
  uskladiDobavljace: () => zahtjev('/primke/uskladi-dobavljace', { method: 'POST' }),
  arossArtikliTrazi: (q = '') => zahtjev(`/integracije/aross/artikli?q=${encodeURIComponent(q)}`),
  arossPosaljiPrimku: (b) => zahtjev('/integracije/aross/primka', { method: 'POST', body: b }),
  arossPonistiPrimku: (id) => zahtjev(`/integracije/aross/primka/${id}/ponisti`, { method: 'POST' }),
  arossPredloziArtikle: (stavke) => zahtjev('/integracije/aross/predlozi-artikle', { method: 'POST', body: { stavke } }),
  arossNoviArtikli: (stavke, jmj) => zahtjev('/integracije/aross/artikli/novi', { method: 'POST', body: { stavke, jmj } }),
  arossMjestaTroska: (q = '') => zahtjev(`/integracije/aross/mjesta-troska?q=${encodeURIComponent(q)}`),
  arossIzdatnicaPriprema: (nalogId) => zahtjev(`/integracije/aross/izdatnica/${nalogId}`),
  arossPosaljiIzdatnicu: (b) => zahtjev('/integracije/aross/izdatnica', { method: 'POST', body: b }),
  // Cjenik nabavnih cijena (uvoz iz „Kocka stanja")
  cjenikStanje: () => zahtjev('/integracije/cjenik'),
  cjenikUvoz: (file) => { const fd = new FormData(); fd.append('datoteka', file); return zahtjev('/integracije/cjenik/uvoz', { method: 'POST', form: fd }) },
  arossKreirajArtikl: (b) => zahtjev('/integracije/aross/artikl', { method: 'POST', body: b }),

  // Šteta
  stete: () => zahtjev('/stete'),
  glasovniParseStete: (tekst, vozaci) =>
    zahtjev('/stete/glasovni-parse', { method: 'POST', body: { tekst, vozaci } }),
  procijeniStetu: (opis, vozilo_id) =>
    zahtjev('/stete/procjena', { method: 'POST', body: { opis, vozilo_id: vozilo_id || null } }),
  kreirajStetu: (b) => zahtjev('/stete', { method: 'POST', body: b }),
  azurirajStetu: (id, b) => zahtjev(`/stete/${id}`, { method: 'PATCH', body: b }),
  obrisiStetu: (id) => zahtjev(`/stete/${id}`, { method: 'DELETE' }),
  dodajStetaFoto: (id, fd) => zahtjev(`/stete/${id}/fotografije`, { method: 'POST', form: fd }),
  obrisiStetaFoto: (id, fid) => zahtjev(`/stete/${id}/fotografije/${fid}`, { method: 'DELETE' }),

  // Inventura + 3D skladište (Toni 04.12.2026.)
  inventura: () => zahtjev('/inventura'),
  inventuraUpisi: (b) => zahtjev('/inventura/stavke', { method: 'POST', body: b }),
  inventuraObrisi: (id) => zahtjev(`/inventura/stavke/${id}`, { method: 'DELETE' }),
  inventuraPremjesti: (id, b) => zahtjev(`/inventura/stavke/${id}/premjesti`, { method: 'PUT', body: b }),
  regalNovi: (b) => zahtjev('/inventura/regali', { method: 'POST', body: b }),
  regalUredi: (id, b) => zahtjev(`/inventura/regali/${id}`, { method: 'PUT', body: b }),
  regalObrisi: (id) => zahtjev(`/inventura/regali/${id}`, { method: 'DELETE' }),

  // Primke robe (otpremnice dobavljača — skladište)
  primke: () => zahtjev('/primke'),
  izdatniceSve: () => zahtjev('/primke/izdatnice'),
  // Izdatnice bez naloga (Toni 17.12.2026.): vezane samo uz GB; označe se i pošalju u Apross
  izdatniceBezNaloga: () => zahtjev('/primke/izdatnice-bez-naloga'),
  urediIzdatnicuBezNaloga: (id, b) => zahtjev(`/primke/izdatnice-bez-naloga/${id}`, { method: 'PATCH', body: b }),
  vratiIzdatnicuBezNaloga: (id) => zahtjev(`/primke/izdatnice-bez-naloga/${id}`, { method: 'DELETE' }),
  posaljiIzdatniceBezNaloga: (ids) => zahtjev('/primke/izdatnice-bez-naloga/posalji', { method: 'POST', body: { ids } }),
  neizdano: (dani = 0, prijedlozi = false) => zahtjev(`/primke/neizdano?dani=${dani}${prijedlozi ? '&prijedlozi=1' : ''}`),
  // Skladište → Evidencija artikala (17.12.2026.): stavke na nalozima (rezervirano / izdano / zapelo)
  evidencijaArtikala: (f = {}) => zahtjev('/evidencija-artikala' + upitEvArt(f)),
  evidencijaPoArtiklu: (q = '', bezPrimki = true) => zahtjev(`/evidencija-artikala/po-artiklu?q=${encodeURIComponent(q)}${bezPrimki ? '' : '&bez_primki=0'}`),
  evidencijaRazduzi: (id) => zahtjev('/evidencija-artikala/razduzi', { method: 'POST', body: { izdatnica_id: id } }),
  preuzmiEvidencijuArtikalaExcel: async (f = {}) => {
    const headers = { 'X-Jezik': jezikAplikacije() }
    if (getToken()) headers.Authorization = `Bearer ${getToken()}`
    const res = await fetch(BASE + '/api/evidencija-artikala/izvoz.xlsx' + upitEvArt(f), { headers })
    if (!res.ok) throw new Error(tBez('EvArt.izvozGreska', { status: res.status }))
    return res.blob()
  },
  // Skladište → Za potvrdu (14.12.2026.): prijedlog kamo je otišla stavka; ✅ potvrdi / ✏️ ispravi
  zaPotvrdu: (stanje = 'ceka', vrsta = '', pouzdanost = '') =>
    zahtjev(`/skladiste/za-potvrdu?stanje=${stanje}&vrsta=${vrsta}&pouzdanost=${pouzdanost}&limit=1000`),
  zaPotvrduPotvrdi: (id) => zahtjev(`/skladiste/za-potvrdu/${id}/potvrdi`, { method: 'POST' }),
  zaPotvrduIspravi: (id, b) => zahtjev(`/skladiste/za-potvrdu/${id}/ispravi`, { method: 'POST', body: b }),
  trosakPoVozilu: (od = '', do_ = '') => zahtjev(`/primke/trosak-po-vozilu?od=${od}&do=${do_}`),
  primka: (id) => zahtjev(`/primke/${id}`),
  primkaStornoObradjeno: (id, ponisti = false) => zahtjev(`/primke/${id}/storno-obradjeno${ponisti ? '?ponisti=true' : ''}`, { method: 'POST' }),
  uploadStranicaOtpremnice: (fd) => zahtjev('/primke/stranica', { method: 'POST', form: fd }),
  // Čitanje u POZADINI: start vrati id posla, pa se stanje provjerava svake 2,5 s
  // (duga otpremnica se čita i preko minute — jedan dugi zahtjev mobitel prekine).
  procitajOtpremnicu: async (fotke) => {
    const s = await zahtjev('/primke/procitaj/start', { method: 'POST', body: { fotke } })
    if (!s.ai) return { ai: false }
    const kraj = Date.now() + 10 * 60 * 1000
    let greskeMreze = 0
    while (Date.now() < kraj) {
      await new Promise((r) => setTimeout(r, 2500))
      let p
      try { p = await zahtjev(`/primke/procitaj/posao/${s.posao_id}`) }
      catch (e) {
        // kratki prekid mreže (npr. mobitel mijenja signal) — probaj dalje; 404 = posao izgubljen
        if (/nije pronađeno/.test(e.message || '') || ++greskeMreze > 10) throw e
        continue
      }
      greskeMreze = 0
      if (p.status === 'gotovo') return p.rezultat
      // Prava poruka greške na SVIM jezicima: preveden uvod + izvorni razlog (07.12.2026.)
      if (p.status === 'greska') {
        if (trenutniJezikHr() && p.greska) throw new Error(p.greska)
        throw new Error(p.detalj ? tBez('api.otpremnicaGreskaDetalj', { detalj: p.detalj }) : tBez('api.otpremnicaGreska'))
      }
    }
    throw new Error(tBez('api.citanjePredugo'))
  },
  kreirajPrimku: (b) => zahtjev('/primke', { method: 'POST', body: b }),
  azurirajPrimku: (id, b) => zahtjev(`/primke/${id}`, { method: 'PATCH', body: b }),
  obrisiPrimku: (id) => zahtjev(`/primke/${id}`, { method: 'DELETE' }),
  narucitelji: () => zahtjev('/primke/narucitelji'),
  urediStavku: (id, idx, b) => zahtjev(`/primke/${id}/stavka/${idx}`, { method: 'PATCH', body: b }),
  dodajRazduzenje: (id, idx, b) => zahtjev(`/primke/${id}/stavka/${idx}/razduzenje`, { method: 'POST', body: b }),
  obrisiRazduzenje: (id, idx, rid) => zahtjev(`/primke/${id}/stavka/${idx}/razduzenje/${rid}`, { method: 'DELETE' }),
  gbSkupno: (b) => zahtjev('/primke/gb-skupno', { method: 'POST', body: b }),
  rasporedStavke: (b) => zahtjev('/primke/raspored', { method: 'POST', body: b }),
  razduziSkupno: (b) => zahtjev('/primke/razduzi-skupno', { method: 'POST', body: b }),
  ponistiSkupno: (b) => zahtjev('/primke/razduzi-skupno/ponisti', { method: 'POST', body: b }),
  // Dispečer dijelovi: operacije koje čekaju dijelove (po GB) + „dio stigao → vrati mehaničaru"
  cekaDijelove: (gb) => zahtjev('/dispecer/ceka-dijelove' + (gb ? `?gb=${encodeURIComponent(gb)}` : '')),
  dioStigao: (zadatakId) => zahtjev(`/dispecer/dio-stigao/${zadatakId}`, { method: 'POST' }),
  preuzmiPrimkeExcel: async () => {
    const res = await fetch(BASE + '/api/primke/izvoz.xlsx', {
      headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
    })
    if (!res.ok) throw new Error(`Izvoz nije uspio (${res.status})`)
    return res.blob()
  },
  // Nabava → Cijene dijelova (08.12.2026.)
  cijeneDijelovi: (q = '', sve = false) => zahtjev(`/cijene/dijelovi?q=${encodeURIComponent(q)}${sve ? '&sve=true' : ''}`),
  cijenaDio: (kljuc) => zahtjev(`/cijene/dio?kljuc=${encodeURIComponent(kljuc)}`),
  cijeneDobavljaci: () => zahtjev('/cijene/dobavljaci'),
  cijeneSpoji: (a, b) => zahtjev('/cijene/spoji', { method: 'POST', body: { a, b } }),
  cijeneRazdvoji: (kljuc) => zahtjev('/cijene/razdvoji', { method: 'POST', body: { kljuc } }),
  cjenici: () => zahtjev('/cijene/cjenici'),
  obrisiCjenik: (id) => zahtjev(`/cijene/cjenik/${id}`, { method: 'DELETE' }),
  uveziCjenik: (fd) => zahtjev('/cijene/cjenik', { method: 'POST', form: fd }),
  cjenikPosao: (id) => zahtjev(`/cijene/cjenik/posao/${id}`),
  preuzmiCijeneExcel: async (q = '') => {
    const res = await fetch(BASE + `/api/cijene/izvoz.xlsx?q=${encodeURIComponent(q)}`, {
      headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
    })
    if (!res.ok) throw new Error(tBez('Cijene.izvozGreska', { status: res.status }))
    return res.blob()
  },
  preuzmiPrimkuExcel: async (id) => {
    const res = await fetch(BASE + `/api/primke/${id}/izvoz.xlsx`, {
      headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
    })
    if (!res.ok) throw new Error(`Izvoz nije uspio (${res.status})`)
    return res.blob()
  },

  // Evidencija radnog vremena
  evidencijaMjesec: (godina, mjesec) => zahtjev(`/evidencija?godina=${godina}&mjesec=${mjesec}`),
  spremiEvidenciju: (b) => zahtjev('/evidencija', { method: 'PUT', body: b }),
  uzimanjaPopis: (godina, mjesec) => zahtjev(`/evidencija/uzimanja?godina=${godina}&mjesec=${mjesec}`),
  uzimanjeDodaj: (b) => zahtjev('/evidencija/uzimanja', { method: 'POST', body: b }),
  uzimanjeObrisi: (id) => zahtjev(`/evidencija/uzimanja/${id}`, { method: 'DELETE' }),
  preuzmiEvidencijuExcel: async (godina, mjesec) => {
    const res = await fetch(BASE + `/api/evidencija/izvoz.xlsx?godina=${godina}&mjesec=${mjesec}`, {
      headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
    })
    if (!res.ok) throw new Error(`Izvoz nije uspio (${res.status})`)
    return res.blob()
  },

  // 3D radiona s kamerama — stranica dolazi kao tekst (samo uz prijavu) i ide u okvir
  radiona3dStranica: async () => {
    const res = await fetch(BASE + '/api/radiona3d/stranica', {
      headers: getToken() ? { Authorization: `Bearer ${getToken()}` } : {},
    })
    if (res.status === 401) { setToken(null); location.href = '/prijava'; throw new Error(tBez('api.sesijaIstekla')) }
    if (res.status === 403) throw new Error(tBez('api.nema3d'))
    if (!res.ok) throw new Error(tBez('api.greska3d', { status: res.status }))
    return res.text()
  },

  // Flota OS (GPS) dijagnostika
  flotaStatus: () => zahtjev('/flota/status'),
  flotaProvjeri: () => zahtjev('/flota/provjeri', { method: 'POST' }),

  // Imenik telefona — samo čitanje (izvor je Flota OS)
  imenik: (osvjezi = false) => zahtjev('/imenik' + (osvjezi ? '?osvjezi=1' : '')),
  // Upis SAMO za odjel RADIONA (ide u Flotu; vraća svježi imenik)
  imenikRadionaSpremi: (zapis) => zahtjev('/imenik/radiona', { method: 'POST', body: zapis }),
  imenikRadionaAktivan: (id, aktivan) => zahtjev(`/imenik/radiona/${id}/aktivan?aktivan=${aktivan}`, { method: 'POST' }),

  // 👥 Tko što radi — izračun je u Flota OS-u, ovdje samo prikaz (svi prijavljeni)
  tkoStoRadi: (osvjezi = false) => zahtjev('/tko-sto-radi' + (osvjezi ? '?osvjezi=1' : '')),

  // Push
  pushKljuc: () => zahtjev('/push/kljuc'),
  pushPretplata: (subscription) => zahtjev('/push/pretplata', { method: 'POST', body: { subscription } }),
  pushTest: () => zahtjev('/push/test', { method: 'POST' }),
}
