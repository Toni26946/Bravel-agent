import { useEffect, useRef, useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from './auth'
import { api } from './api'
import { useT } from './i18n'
import { jeSamoEvidencija, MODULI } from './moduli'
import IzlazakObavijest from './IzlazakObavijest'

// DEMO build (prodaja): „Tko što radi” i Imenik čitaju Flota OS, a demo nema nijednu vanjsku vezu — tih kartica u demu nema.
const DEMO = import.meta.env.MODE === 'demo'


// Jedinstven redoslijed kartica u izborniku — isti za SVE korisnike.
const NAV_RED = [
  '/karta',   // 🗺 Karta radione na vrhu (Toni 07.12.2026.)
  '/tko-sto-radi',   // 👥 Tko što radi (Toni 08.12.2026.)
  '/plan', '/radiona-3d', 'grupa:plan',
  '/izbornik', '/vozila-u-radu', '/nalozi', '/izasli',
  '/samostalno', '/moja-radiona', '/moj-ucinak', '/prijave',
  'grupa:vozila', 'grupa:skladiste', '/skladiste', '/skladiste/dashboard', '/evidencija',
  '/zaduzenja', '/slobodni-vozaci', '/alat-radnika', '/radnici', '/pregledi', '/poslovodja', '/steta',
  '/imenik', '/profil',
]

// Računalo, širok ekran (Toni 17.12.2026.): stranice s tablicama i dugim popisima koriste širinu
// prozora umjesto uske kolone s praznim rubovima. Na jednom mjestu da nova stranica s tablicom
// ne ostane uska. Obrasci i detalji (otvoreni unutar iste stranice, `nazad` = funkcija) ostaju uski.
// Mobitel se ne mijenja (pravila su u styles.css samo za ekrane ≥ 860 px).
const S_TABLICOM = ['/skladiste', '/skladiste/neizdano', '/skladiste/izdatnice', '/evidencija', '/prikapcanje',
  '/imenik', '/parkiranje', '/poslovodja', '/pregledi', '/michelin', '/vozaci', '/zaduzenja', '/testovi-kocnica']
const S_POPISOM = ['/skladiste/dashboard', '/skladiste/primke', '/nalozi']

export default function Layout({ naslov, nazad, children, akcija, siroko = false }) {
  const { korisnik } = useAuth()
  const { t } = useT()
  const nav = useNavigate()
  const lok = useLocation()
  // Natrag: gumb u zaglavlju i hardverska/preglednicka tipka Back rade istu stvar.
  const idiNazad = () => {
    if (typeof nazad === 'function') nazad()
    else if (nazad) nav(nazad === true ? -1 : nazad)
  }
  const nazadRef = useRef(idiNazad)
  nazadRef.current = idiNazad
  useEffect(() => {
    if (!nazad) return
    // Gurni "cuvar" u povijest pa prvi Back pokrene isto sto i gumb (ne izlazi iz appa).
    window.history.pushState(null, '', window.location.href)
    const naBack = () => nazadRef.current()
    window.addEventListener('popstate', naBack)
    return () => window.removeEventListener('popstate', naBack)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])
  // Lijevi izbornik: skupljen (samo ikone) ili raširen (ikone + tekst). Pamti se.
  // 🔒 Zaključan (Toni 25.11.2026.): ostaje raširen i klik na karticu ga ne skuplja
  // (samo na računalu — na mobitelu je izbornik panel preko sadržaja pa se uvijek zatvara).
  const mobitel = () => typeof window !== 'undefined' && window.matchMedia && window.matchMedia('(max-width: 760px)').matches
  // Veljko 18.12.2026. (#1013): na računalu je izbornik ZADANO otvoren i zaključan.
  // Novi ključ (`nav_zakljucan2`) da vrijedi i onima kojima je stari ključ već bio „0";
  // tko ga ☰ gumbom skupi ili otključa, taj izbor se pamti.
  const [zakljucan, setZakljucan] = useState(() => {
    try {
      const v = localStorage.getItem('nav_zakljucan2')
      if (v !== null) return v === '1'
      return !mobitel()
    } catch (_) { return false }
  })
  const [navOtvoren, setNavOtvoren] = useState(() => {
    try {
      if (zakljucan && !mobitel()) return true
      const v = localStorage.getItem('nav_otvoren'); if (v !== null) return v === '1'
    } catch (_) { /* */ }
    return false   // zadano skupljeno; otvara/zatvara se ☰ gumbom kraj loga
  })
  const postaviZakljucan = (z) => {
    try { localStorage.setItem('nav_zakljucan2', z ? '1' : '0') } catch (_) { /* */ }
    setZakljucan(z)
  }
  const toggleNav = () => setNavOtvoren((o) => {
    const n = !o
    try { localStorage.setItem('nav_otvoren', n ? '1' : '0') } catch (_) { /* */ }
    if (!n && !mobitel()) postaviZakljucan(false)   // ručno skupljen na računalu = otključan
    return n
  })
  // Klik na pravu karticu zatvori (skupi) izbornik — na svim širinama. Grupe
  // (padajući podizbornici) ga NE zatvaraju (vidi toggleGrupa dolje).
  // localStorage se piše ODMAH, ne u updateru: svaka stranica ima svoj <Layout>, pa se
  // kod prelaska na drugu karticu stari odmontira prije nego mu se updater izvrši —
  // nova stranica bi pročitala „otvoreno" i izbornik bi ostao (trebao je drugi klik, #319).
  const zatvoriNav = () => {
    if (zakljucan && !mobitel()) return   // 🔒 zaključan izbornik ostaje otvoren
    try { localStorage.setItem('nav_otvoren', '0') } catch (_) { /* */ }
    setNavOtvoren(false)
  }
  // Otvorene grupe (padajući podizbornici) — pamti se.
  const [grupeOtvorene, setGrupeOtvorene] = useState(() => {
    try { return JSON.parse(localStorage.getItem('nav_grupe') || '{}') } catch (_) { return {} }
  })
  const toggleGrupa = (id) => setGrupeOtvorene((g) => {
    const n = { ...g, [id]: !g[id] }
    try { localStorage.setItem('nav_grupe', JSON.stringify(n)) } catch (_) { /* */ }
    return n
  })

  // Pažnja voditelja: brojevi za crvene oznake na karticama (Spremne, Izašli, Prijave).
  const [paznja, setPaznja] = useState({})
  const voditeljski = korisnik?.uloga === 'voditelj' || korisnik?.uloga === 'poslovodja'
  useEffect(() => {
    if (!voditeljski) { setPaznja({}); return }
    let ziv = true
    const uc = () => api.paznja().then((p) => { if (ziv) setPaznja(p || {}) }).catch(() => {})
    uc()
    const id = setInterval(uc, 60000)
    return () => { ziv = false; clearInterval(id) }
  }, [voditeljski])
  // Radnik: badge "za potvrdu" na „Moja radiona".
  const [mojeZaPotvrdu, setMojeZaPotvrdu] = useState(0)
  const jeRadnik = korisnik?.uloga === 'radnik'
  useEffect(() => {
    if (!jeRadnik) { setMojeZaPotvrdu(0); return }
    let ziv = true
    const uc = () => api.planMoje().then((d) => {
      if (ziv) setMojeZaPotvrdu((d.ops || []).filter((o) => o.status === 'ceka' || o.status === 'pauza').length)
    }).catch(() => {})
    uc()
    const id = setInterval(uc, 30000)
    return () => { ziv = false; clearInterval(id) }
  }, [jeRadnik])
  const paznjaZa = (putanja) => {
    const m = { '/prikljucna': paznja.spremne, '/izasli': paznja.izasli, '/prijave': paznja.prijave, '/moja-radiona': mojeZaPotvrdu }
    return m[putanja] || 0
  }
  // Plutajući "+" za novi nalog — svugdje osim na stranicama prijava
  // (ondje je vlastiti "+" za novu prijavu) i na samoj stranici kreiranja.
  const prikaziPlus = (korisnik?.uloga === 'voditelj' || korisnik?.uloga === 'poslovodja')
    && !lok.pathname.startsWith('/prijave')
    && lok.pathname !== '/nalozi/novi'

  // Pristup Planu radione: vlasnik (ai_poslovodja) ILI kome je dodijeljen modul '/plan'.
  const planPristup = !!(korisnik?.ai_poslovodja
    || (Array.isArray(korisnik?.moduli) && korisnik.moduli.includes('/plan')))

  const tabovi = []
  const grupaVozila = (jeVoditelj) => ({
    grupa: 'vozila', ikona: '🚙', txt: t('tab.vozila'),
    djeca: [
      { do: '/vozila', ikona: '📋', txt: t('tab.popisVozila') },
      ...(jeVoditelj ? [{ do: '/sifrarnik', ikona: '📖', txt: t('tab.sifrarnik') }] : []),
      // Priključna vozila — gdje je što (25.11.2026.: zamjenjuje „Slobodna" i „Spremna").
      { do: '/prikljucna', ikona: '🛻', txt: t('tab.prikljucna') },
      { do: '/prikapcanje', ikona: '🔗', txt: t('tab.prikapcanje') },
      { do: '/servisi', ikona: '🛢️', txt: t('tab.servisi') },
      // 🛞 Michelin ugovor (08.12.2026.: prebačeno iz Flota OS-a, RN je glavni izvor)
      ...(DEMO ? [] : [{ do: '/michelin', ikona: '🛞', txt: t('tab.michelin') }]),   // demo: bez te kartice
      // 🛞 Evidencija guma (08.12.2026.)
      { do: '/gume', ikona: '🛞', txt: t('Gume.tab') },
    ],
  })
  // Plan radione (grupa): dnevni radni pregledi. (Plan je zasebna direktna kartica iznad.)
  const grupaPlan = () => ({
    grupa: 'plan', ikona: '📋', txt: t('tab.pregledRadova'),
    djeca: [
      { do: '/izbornik', ikona: '🗂️', txt: t('tab.izbornik') },
      { do: '/vozila-u-radu', ikona: '🚚', txt: t('tab.vozilaURadu') },
      { do: '/nalozi', ikona: '🔧', txt: t('tab.nalozi') },
      { do: '/izasli', ikona: '🛣️', txt: t('tab.izasli') },
      { do: '/testovi-kocnica', ikona: '🛞', txt: t('tab.testoviKocnica') },
    ],
  })
  // Skladište (grupa): Stanje · Primke · Izdatnice · Nabava dijelova · Evidencija dijelova.
  const grupaSkladiste = () => ({
    grupa: 'skladiste', ikona: '📦', txt: t('tab.skladiste'),
    djeca: [
      { do: '/skladiste', ikona: '📦', txt: t('skl.stanjeTab'), end: true },
      { do: '/skladiste/primke', ikona: '📥', txt: t('skl.primkeTab') },
      { do: '/skladiste/izdatnice', ikona: '📤', txt: t('skl.izdatniceTab') },
      { do: '/skladiste/evidencija-artikala', ikona: '🧾', txt: t('EvArt.tab') },
      { do: '/skladiste/neizdano', ikona: '⏳', txt: t('Neizdano.tab') },
      { do: '/skladiste/za-potvrdu', ikona: '✅', txt: t('ZaPotvrdu.tab') },
      { do: '/skladiste/narudzbe', ikona: '🛒', txt: t('skl.narudzbeTab') },
      { do: '/skladiste/dashboard', ikona: '📊', txt: t('skl.dashboard') },
      { do: '/skladiste/inventura', ikona: '🔢', txt: t('Inventura.tab') },
      { do: '/skladiste/cijene', ikona: '💶', txt: t('Cijene.tab') },
      { do: '/skladiste/upute', ikona: '📘', txt: t('SklUpute.tab') },
    ],
  })
  if (korisnik?.uloga === 'vozac') {
    tabovi.push({ do: '/prijave', ikona: '📋', txt: t('tab.prijave') })
  }
  if (korisnik?.uloga === 'voditelj') {
    if (planPristup) tabovi.push({ do: '/plan', ikona: '📋', txt: t('tab.plan') })
    tabovi.push({ do: '/radiona-3d', ikona: '🏭', txt: t('tab.radiona3d') })
    tabovi.push({ do: '/karta', ikona: '🗺', txt: t('Karta.tab') })
    tabovi.push(grupaPlan())
    tabovi.push(grupaVozila(true))
    tabovi.push(grupaSkladiste())
    tabovi.push({ do: '/zaduzenja', ikona: '🧾', txt: t('tab.zaduzenja') })
    tabovi.push({ do: '/slobodni-vozaci', ikona: '🧑‍✈️', txt: t('tab.slobodniVozaci') })
    tabovi.push({ do: '/alat-radnika', ikona: '🧰', txt: t('tab.alatRadnika') })
    tabovi.push({ do: '/radnici', ikona: '👷', txt: t('tab.radnici') })
    tabovi.push({ do: '/pregledi', ikona: '🗓️', txt: t('tab.pregledi') })
    if (korisnik.ai_poslovodja) tabovi.push({ do: '/poslovodja', ikona: '🧠', txt: t('tab.poslovodja') })
    tabovi.push({ do: '/steta', ikona: '💥', txt: t('tab.steta') })
  }
  if (korisnik?.uloga === 'poslovodja') {
    if (planPristup) tabovi.push({ do: '/plan', ikona: '📋', txt: t('tab.plan') })
    tabovi.push({ do: '/radiona-3d', ikona: '🏭', txt: t('tab.radiona3d') })
    tabovi.push({ do: '/karta', ikona: '🗺', txt: t('Karta.tab') })
    tabovi.push(grupaPlan())
    tabovi.push(grupaVozila(false))
    tabovi.push(grupaSkladiste())
    tabovi.push({ do: '/zaduzenja', ikona: '🧾', txt: t('tab.zaduzenja') })
    tabovi.push({ do: '/slobodni-vozaci', ikona: '🧑‍✈️', txt: t('tab.slobodniVozaci') })
    tabovi.push({ do: '/alat-radnika', ikona: '🧰', txt: t('tab.alatRadnika') })
    tabovi.push({ do: '/pregledi', ikona: '🗓️', txt: t('tab.pregledi') })
    if (korisnik.ai_poslovodja) tabovi.push({ do: '/poslovodja', ikona: '🧠', txt: t('tab.poslovodja') })
  }
  if (korisnik?.uloga === 'skladistar') {
    tabovi.push(grupaSkladiste())
    tabovi.push({ do: '/karta', ikona: '🗺', txt: t('Karta.tab') })
  }
  if (korisnik?.uloga === 'radnik') {
    // „Moja radiona" maknuta — mehaničar radi isključivo preko WhatsApp poveznice.
    tabovi.push({ do: '/moj-ucinak', ikona: '🏆', txt: t('tab.mojUcinak') })
    tabovi.push({ do: '/nalozi', ikona: '🔧', txt: t('tab.nalozi') })
  }
  // „Radno vrijeme" (evidencija) vidi samo Marina, Akshay i vlasnik (Toni) — ne cijela uloga.
  {
    const un = (korisnik?.korisnicko_ime || '').toLowerCase()
    const im = (korisnik?.ime || '').toLowerCase()
    if (korisnik?.ai_poslovodja || im.includes('akshay') || un === 'akshay' || (im.includes('marina') && im.includes('pejkov'))) {
      tabovi.push({ do: '/evidencija', ikona: '🕒', txt: t('tab.evidencija') })
    }
  }
  // Imenik telefona (samo čitanje, iz Flota OS-a): vlasnik ILI tko ima dodijeljen modul '/imenik'.
  if (korisnik?.imenik && !DEMO) tabovi.push({ do: '/imenik', ikona: '☎️', txt: t('tab.imenik') })
  // Voditelju Profil ide gore desno (u zaglavlje), ostalima u izbornik.
  if (korisnik?.uloga !== 'voditelj') {
    tabovi.push({ do: '/profil', ikona: '👤', txt: t('tab.profil') })
  }

  // Moduli po korisniku (allow-lista, samo za kartice iz kataloga MODULI).
  // Ako je postavljena: korisnik vidi TOČNO te kartice iz kataloga (može i dobiti
  // i izgubiti). Posebne stavke (grupe, Profil, evidencija, AI…) ostaju po ulozi.
  let vidljiviTabovi = tabovi
  // „Samo Plan radione": korisniku je dodijeljen isključivo modul '/plan' →
  // u izborniku vidi SAMO karticu Plan radione (bez grupa i ostalih kartica).
  const planSamo = Array.isArray(korisnik?.moduli)
    && korisnik.moduli.length === 1 && korisnik.moduli[0] === '/plan'
  if (planSamo) {
    vidljiviTabovi = tabovi.filter((x) => x.do === '/plan')
  } else if (Array.isArray(korisnik?.moduli)) {
    const kataloskiKljucevi = new Set(MODULI.map((m) => m.key))
    const dopusteni = new Set(korisnik.moduli)
    // '/plan' je izuzet iz filtra — njegovu vidljivost odlučuje gornji push (planPristup).
    // '/imenik' isto — odlučuje korisnik.imenik (vlasnik ILI modul).
    // '/slobodni-vozaci' i '/alat-radnika' voditelj/poslovođa vide uvijek (nova kartica — ne skriva se starim popisima modula).
    const uvijekSlobodni = korisnik?.uloga === 'voditelj' || korisnik?.uloga === 'poslovodja'
    vidljiviTabovi = tabovi.filter((x) => x.do === '/plan' || x.do === '/imenik' || x.do === '/karta' || (x.do === '/radiona-3d' && korisnik?.ai_poslovodja) || (uvijekSlobodni && (x.do === '/slobodni-vozaci' || x.do === '/alat-radnika')) || !(x.do && kataloskiKljucevi.has(x.do) && !dopusteni.has(x.do)))
    // Prisutni = i top-level i djeca grupa (da se modul ne doda duplo kao zasebna kartica).
    const prisutni = new Set()
    vidljiviTabovi.forEach((x) => { if (x.do) prisutni.add(x.do); if (x.djeca) x.djeca.forEach((d) => prisutni.add(d.do)) })
    for (const m of MODULI) {
      // '/plan' i '/imenik' se dodaju gore (planPristup / korisnik.imenik), ne ovdje.
      if (m.key === '/plan' || m.key === '/imenik' || m.key === '/valjci' || m.key === '/evidencija-citanje') continue   // valjci = zasebna app; evidencija-citanje = način rada, ne kartica
      if (dopusteni.has(m.key) && !prisutni.has(m.key)) {
        vidljiviTabovi.push({ do: m.key, ikona: m.ikona, txt: m.literal ? m.txt : t(m.txt) })
      }
    }
  }

  // 👥 Tko što radi vide SVI korisnici (i uz vlastiti popis modula); mehaničarsko sučelje se ne dira.
  if (!DEMO && korisnik && korisnik.uloga !== 'radnik' && !vidljiviTabovi.some((x) => x.do === '/tko-sto-radi')) {
    vidljiviTabovi = [...vidljiviTabovi, { do: '/tko-sto-radi', ikona: '👥', txt: t('tab.tkoStoRadi') }]
  }
  // 🕒 „Samo radno vrijeme" (gledanje, npr. plaće — Toni 09.12.2026.): SAMO evidencija + Profil.
  if (jeSamoEvidencija(korisnik)) {
    vidljiviTabovi = [
      { do: '/evidencija', ikona: '🕒', txt: t('tab.evidencija') },
      { do: '/profil', ikona: '👤', txt: t('tab.profil') },
    ]
  }

  // Jedinstven redoslijed kartica za SVE korisnike (bez obzira na ulogu/dodjelu).
  const red = (x) => {
    const i = NAV_RED.indexOf(x.do || ('grupa:' + x.grupa))
    return i === -1 ? 999 : i
  }
  vidljiviTabovi = [...vidljiviTabovi].sort((a, b) => red(a) - red(b))

  // 📱 Donja navigacija (samo mobitel, 09.12.2026.): najčešće kartice uloge + „☰ Više" (cijeli
  // izbornik). Ako korisnik ima ≤ 5 kartica, sve su dolje i „Više" ne treba.
  const listovi = []
  vidljiviTabovi.forEach((x) => { if (x.djeca) x.djeca.forEach((d) => listovi.push(d)); else listovi.push(x) })
  const naPutanji = (d) => lok.pathname === d || (d !== '/skladiste' && lok.pathname.startsWith(d + '/'))
  let donji
  if (listovi.length <= 5) {
    donji = listovi
  } else {
    const uloga = korisnik?.uloga
    const zeljeni = uloga === 'skladistar'
      ? ['/skladiste', '/skladiste/primke', '/skladiste/narudzbe', '/skladiste/izdatnice']
      : uloga === 'radnik' ? ['/moj-ucinak', '/nalozi', '/profil']
        : jeSamoEvidencija(korisnik) ? ['/evidencija', '/profil']
          : ['/plan', '/izbornik', '/nalozi', '/vozila', '/skladiste/narudzbe']
    donji = zeljeni.map((d) => listovi.find((x) => x.do === d)).filter(Boolean)
    if (donji.length < 4) listovi.forEach((x) => { if (donji.length < 4 && !donji.includes(x)) donji.push(x) })
    donji = donji.slice(0, 4)
  }
  const viseAktivno = !donji.some((x) => naPutanji(x.do)) && listovi.some((x) => naPutanji(x.do))

  return (
    <div className={'app' + (navOtvoren ? ' nav-open' : '') + (korisnik?.uloga !== 'radnik' ? ' mob-ured' : '')}>
      <header className="topbar">
        <button className="nav-toggle" onClick={toggleNav} aria-label={t('nav.izbornik')} title={t('nav.izbornik')}>☰</button>
        <img src="/bravel-logo.png" alt="Bravel" className="topbar-logo" />
        {nazad && (
          <button type="button" className="nazad" onClick={idiNazad} aria-label={t('nav.natrag')}>
            <span className="nazad-ikona" aria-hidden="true">‹</span>
            <span className="nazad-txt">{t('nav.natrag')}</span>
          </button>
        )}
        <h1>{naslov}</h1>
        {akcija}
        {!akcija && korisnik && <span className="uloga">{t('uloga.' + korisnik.uloga)}</span>}
        {korisnik?.uloga === 'voditelj' && (
          <NavLink to="/profil" title={t('tab.profil')}
            className={({ isActive }) => 'topbar-profil' + (isActive ? ' akt' : '')}>
            <span className="tp-ikona">👤</span>
            <span className="tp-txt">{t('tab.profil')}</span>
          </NavLink>
        )}
      </header>
      <nav className="tabbar">
        {navOtvoren && (
          <button type="button" className={'nav-zakljucaj' + (zakljucan ? ' akt' : '')}
            onClick={() => postaviZakljucan(!zakljucan)}
            title={zakljucan ? t('nav.zakljucanTitle') : t('nav.zakljucajTitle')}>
            <span className="ikona">{zakljucan ? '🔒' : '🔓'}</span>
            <span className="txt">{zakljucan ? t('nav.zakljucan') : t('nav.zakljucaj')}</span>
          </button>
        )}
        {vidljiviTabovi.map((item) => {
          if (!item.djeca) {
            const n = paznjaZa(item.do)
            return (
              <NavLink key={item.do} to={item.do} onClick={zatvoriNav}
                className={({ isActive }) => (isActive ? 'akt' : '') + (n > 0 ? ' paznja' : '')}>
                <span className="ikona">{item.ikona}</span>
                <span className="txt">{item.txt}</span>
                {n > 0 && <span className="nav-badge">{n}</span>}
              </NavLink>
            )
          }
          const djetetAktivno = item.djeca.some((d) => lok.pathname === d.do || lok.pathname.startsWith(d.do + '/'))
          const otvorena = grupeOtvorene[item.grupa] ?? djetetAktivno
          const grupaPaznja = item.djeca.reduce((s, d) => s + paznjaZa(d.do), 0)
          return (
            <div key={item.grupa} className={'nav-grupa' + (otvorena ? ' otv' : '')}>
              <button type="button"
                className={'nav-grupa-glava' + (djetetAktivno ? ' akt' : '') + (grupaPaznja > 0 ? ' paznja' : '')}
                onClick={() => toggleGrupa(item.grupa)} aria-expanded={otvorena}>
                <span className="ikona">{item.ikona}</span>
                <span className="txt">{item.txt}</span>
                {grupaPaznja > 0 && !otvorena && <span className="nav-badge">{grupaPaznja}</span>}
                <span className="nav-strelica" aria-hidden="true">{otvorena ? '▾' : '▸'}</span>
              </button>
              {otvorena && item.djeca.map((d) => {
                const dn = paznjaZa(d.do)
                return (
                  <NavLink key={d.do} to={d.do} end={!!d.end} onClick={zatvoriNav}
                    className={({ isActive }) => 'nav-dijete' + (isActive ? ' akt' : '') + (dn > 0 ? ' paznja' : '')}>
                    <span className="ikona">{d.ikona}</span>
                    <span className="txt">{d.txt}</span>
                    {dn > 0 && <span className="nav-badge">{dn}</span>}
                  </NavLink>
                )
              })}
            </div>
          )
        })}
      </nav>
      {navOtvoren && <div className="nav-backdrop" onClick={toggleNav} />}
      {korisnik && !DEMO && <IzlazakObavijest />}
      <main className={'sadrzaj' + (typeof nazad === 'function' ? ''
        : S_TABLICOM.includes(lok.pathname) ? ' siroko tablica'
        : (siroko || S_POPISOM.includes(lok.pathname)) ? ' siroko' : '')}>{children}</main>
      {donji.length > 0 && (
        korisnik?.uloga !== 'radnik' && <nav className="donja-nav" aria-label={t('Mob.navigacija')}>
          {donji.map((x) => {
            const n = paznjaZa(x.do)
            return (
              <NavLink key={x.do} to={x.do} end={x.do === '/skladiste'} onClick={zatvoriNav}
                className={({ isActive }) => 'dn-stavka' + (isActive ? ' akt' : '')}>
                <span className="dn-ik" aria-hidden="true">{x.ikona}</span>
                <span className="dn-txt">{x.txt}</span>
                {n > 0 && <span className="dn-badge">{n}</span>}
              </NavLink>
            )
          })}
          {listovi.length > donji.length && (
            <button type="button" className={'dn-stavka' + (viseAktivno || navOtvoren ? ' akt' : '')} onClick={toggleNav}
              aria-label={t('Mob.izbornik')}>
              <span className="dn-ik" aria-hidden="true">☰</span>
              <span className="dn-txt">{t('Mob.vise')}</span>
            </button>
          )}
        </nav>
      )}
      {prikaziPlus && (
        <button className="fab-novi" onClick={() => nav('/nalozi/novi')} title={t('noviNalog.title')} aria-label={t('noviNalog.title')}>
          +
        </button>
      )}
    </div>
  )
}
