import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { DEMO, useAuth } from '../auth'
import { useT } from '../i18n'
import { Spinner } from '../ui'
import { hrDatum } from '../pregledi'
import MichelinOznaka from '../MichelinOznaka'

// 🛞 GUME UZ VOZILO (Toni 18.12.2026.) — ekran za vulkanizera, mobitel prvo: vozila oko njega →
// shema vozila odozgo (dubina šare po kotaču) → dodir na kotač → dodir na novu gumu = spremljeno
// (uz „Poništi" 10 s). Djelatnik vidi SAMO vozila oko sebe; nigdje mu se ne spominje udaljenost
// ni otkud je položaj (poslužitelj mu to ni ne šalje). Voditelj/poslovođa vide sva vozila.

const BOJA = { dobro: '#1f8a5b', uskoro: '#d97706', zamijeni: '#b91c1c', prazno: '#94a3b8', nepoznato: '#64748b' }
const TEKST = { dobro: '#1f8a5b', uskoro: '#b45309', zamijeni: '#b91c1c', prazno: '#64748b', nepoznato: '#475569' }
const PONISTI_SEK = 10
const SIROKO = () => window.innerWidth >= 1000

const stanjeSare = (mm, boje, ima) => (!ima ? 'prazno' : mm == null ? 'nepoznato'
  : mm < boje.crveno ? 'zamijeni' : mm < boje.zuto ? 'uskoro' : 'dobro')
// gume = {pozicija: guma | mm}; vrati dubinu ili undefined kad na poziciji nema gume
const dubinaNa = (gume, p) => {
  if (!gume || !(p in gume)) return undefined
  const g = gume[p]
  return g && typeof g === 'object' ? g.dubina_mm : g
}

// Raspored kotača na crtežu (vozilo odozgo, naprijed gore) za bilo koju shemu osovina.
function raspored(osovine, prikljucno) {
  const n = osovine.length
  let ys
  let visina
  if (prikljucno) {
    visina = Math.max(470, 150 + n * 80 + 60)
    ys = osovine.map((_, i) => visina - 60 - (n - 1 - i) * 80)
  } else {
    ys = osovine.map((_, i) => (i === 0 ? 100 : 350 + (i - 1) * 76))
    visina = Math.max(470, ys[n - 1] + 120)
  }
  const kotaci = []
  osovine.forEach((o, i) => {
    const os = i + 1
    const cy = ys[i]
    if (o === 'T') {
      kotaci.push({ p: `${os}LV`, x: 36, cy, os }, { p: `${os}LU`, x: 72, cy, os },
        { p: `${os}DU`, x: 240, cy, os }, { p: `${os}DV`, x: 276, cy, os })
    } else {
      const [l, d] = prikljucno ? [64, 248] : [58, 254]
      kotaci.push({ p: `${os}L`, x: l, cy, os }, { p: `${os}D`, x: d, cy, os })
    }
  })
  return { kotaci, ys, visina }
}

export function nazivPozicije(t, p) {
  if (!p) return ''
  if (p.startsWith('R')) return t('Gume.rezerva') + ' ' + p.slice(1)
  const m = /^(\d+)([LD])([VU]?)$/.exec(p)
  if (!m) return p
  return t('GumeV.osovinaN', { n: m[1] }) + ' · ' + (m[2] === 'L' ? t('Gume.lijevo') : t('Gume.desno'))
    + (m[3] ? ' · ' + (m[3] === 'V' ? t('Gume.vanjska') : t('Gume.unutarnja')) : '')
}

// Crtež vozila odozgo. `izrez` = pozicija oko koje se crtež približi; `kotrljaj` = guma koja se
// „dokotrlja" (upravo montirana); `kvacica` = pozicija sa zelenom kvačicom (spremljeno).
function VoziloSvg({ shema, gume, boje, odabrana, onKotac, mini, izrez, kotrljaj, kvacica }) {
  const { t, jezik } = useT()
  const u = useId().replace(/[^a-zA-Z0-9]/g, '')
  const prik = !!shema.prikljucno
  const { kotaci, ys, visina } = useMemo(() => raspored(shema.osovine, prik), [shema.osovine, prik])
  const fmt = (n) => Number(n).toLocaleString(jezik === 'en' ? 'en-GB' : 'hr-HR', { minimumFractionDigits: 1, maximumFractionDigits: 1 })
  const tegljac = /TEGLJ/.test(String(shema.vrsta || '').toUpperCase())
  const zadnja = ys[ys.length - 1]
  let vb = `0 0 340 ${visina}`
  if (izrez) {
    const k = kotaci.find((x) => x.p === izrez)
    if (k) vb = `0 ${Math.max(0, Math.min(visina - 150, k.cy - 75))} 340 150`
  }
  return (
    <svg className={'gu-svg' + (mini ? ' gu-mini' : '')} viewBox={vb} xmlns="http://www.w3.org/2000/svg" role="img"
      aria-label={t('GumeV.crtez')}>
      <defs>
        <linearGradient id={u + 'b'} x1="0" x2="1"><stop offset="0" stopColor="#e3e9f0" /><stop offset=".5" stopColor="#fff" /><stop offset="1" stopColor="#dbe2ea" /></linearGradient>
        <linearGradient id={u + 'g'} x1="0" y1="0" x2="0" y2="1"><stop offset="0" stopColor="#e3efff" /><stop offset="1" stopColor="#8fb6f0" /></linearGradient>
        <pattern id={u + 't'} width="28" height="14" patternUnits="userSpaceOnUse"><rect width="28" height="14" fill="#1f2937" /><path d="M0 11L14 3L28 11" fill="none" stroke="#475569" strokeWidth="3.2" /></pattern>
      </defs>
      {ys.map((cy, i) => {
        const dvostruka = shema.osovine[i] === 'T'
        const [x, w] = dvostruka ? [60, 220] : prik ? [88, 164] : [86, 168]
        return <rect key={'os' + i} x={x} y={cy - 4} width={w} height="8" rx="4" fill="#94a3b8" />
      })}
      {prik ? (
        <>
          <rect x="100" y="12" width="140" height={visina - 32} rx="16" fill={`url(#${u}b)`} stroke="#b6c0cc" />
          <rect x="116" y="12" width="108" height="84" rx="14" fill="#dfe5ec" stroke="#b6c0cc" />
          <circle cx="170" cy="52" r="11" fill="#475569" /><circle cx="170" cy="52" r="4" fill="#cbd5e1" />
          <rect x="166" y="100" width="8" height={visina - 134} fill="#eef1f5" />
          <rect x="108" y={visina - 30} width="26" height="8" rx="3" fill="#ef4444" /><rect x="206" y={visina - 30} width="26" height="8" rx="3" fill="#ef4444" />
        </>
      ) : (
        <>
          <rect x="146" y="164" width="12" height={zadnja - 100} rx="3" fill="#cbd5e1" stroke="#9aa8ba" />
          <rect x="182" y="164" width="12" height={zadnja - 100} rx="3" fill="#cbd5e1" stroke="#9aa8ba" />
          {tegljac ? (
            <><circle cx="170" cy={zadnja - 32} r="27" fill="#d8dee6" stroke="#94a3b8" strokeWidth="1.5" /><circle cx="170" cy={zadnja - 32} r="7" fill="#475569" /></>
          ) : (
            <rect x="104" y="186" width="132" height={zadnja - 120} rx="10" fill={`url(#${u}b)`} stroke="#b6c0cc" />
          )}
          <rect x="120" y="16" width="100" height="76" rx="22" fill={`url(#${u}b)`} stroke="#b6c0cc" />
          <rect x="129" y="22" width="22" height="8" rx="4" fill="#fde68a" /><rect x="189" y="22" width="22" height="8" rx="4" fill="#fde68a" />
          <rect x="108" y="84" width="124" height="90" rx="18" fill={`url(#${u}b)`} stroke="#b6c0cc" />
          <path d="M120 93Q170 84 220 93L212 124Q170 117 128 124Z" fill={`url(#${u}g)`} stroke="#6aa3ea" strokeWidth="1.5" />
          <rect x="124" y="132" width="92" height="34" rx="10" fill="#f3f5f8" stroke="#cbd5e1" />
          <rect x="96" y="96" width="12" height="22" rx="4" fill="#64748b" /><rect x="232" y="96" width="12" height="22" rx="4" fill="#64748b" />
        </>
      )}
      {!mini && ys.map((cy, i) => {
        const bx = shema.osovine[i] === 'T' ? 16 : prik ? 40 : 30
        return (
          <g key={'br' + i}><circle cx={bx} cy={cy} r="11" fill="#fff" stroke="#cbd5e1" />
            <text x={bx} y={cy + 5} textAnchor="middle" fontSize="13" fontWeight="700" fill="#475569">{i + 1}</text></g>
        )
      })}
      {kotaci.map((k) => {
        const mm = dubinaNa(gume, k.p)
        const st = stanjeSare(mm, boje, mm !== undefined)
        const boja = BOJA[st]
        const y = k.cy - 30
        const cx = k.x + 14
        const klase = 'gu-kotac gu-st-' + st + (odabrana === k.p ? ' gu-odabran' : '') + (kotrljaj === k.p ? ' gu-kotrljaj' : '')
        const dodir = !mini && onKotac ? {
          onClick: () => onKotac(k.p), role: 'button', tabIndex: 0,
          onKeyDown: (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onKotac(k.p) } },
          'aria-label': nazivPozicije(t, k.p) + ', ' + (st === 'prazno' ? t('GumeV.bezGume') : mm == null ? t('GumeV.saraNepoznata') : fmt(mm) + ' mm'),
        } : {}
        return (
          <g key={k.p} className={klase} {...dodir}>
            <rect className="gu-halo" x={k.x - 6} y={y - 6} width="40" height="72" rx="15" fill={boja} />
            <rect className="gu-prsten-odabran" x={k.x - 8} y={y - 8} width="44" height="76" rx="16" fill="none" stroke="#1d4ed8" strokeWidth="4" />
            <rect className="gu-prsten" x={k.x - 3.5} y={y - 3.5} width="35" height="67" rx="13" fill="none" stroke={boja} strokeWidth={mini ? 9 : 3.5} />
            {st === 'prazno'
              ? <rect x={k.x} y={y} width="28" height="60" rx="10" fill="#f1f4f8" stroke="#94a3b8" strokeWidth="2" strokeDasharray="5 4" />
              : <rect className="gu-guma" x={k.x} y={y} width="28" height="60" rx="10" fill={`url(#${u}t)`} stroke="#0b1220" />}
            {!mini && (
              <>
                <rect x={cx - 17} y={k.cy - 10} width="34" height="20" rx="10" fill="#fff" stroke={boja} strokeWidth="1.6" />
                <text x={cx} y={k.cy + 5} textAnchor="middle" fontSize="13" fontWeight="800" fill={TEKST[st]}>
                  {st === 'prazno' ? '+' : mm == null ? '?' : fmt(mm)}</text>
              </>
            )}
            {/* veća nevidljiva površina za prst */}
            <rect x={k.x - 4} y={y - 6} width="36" height="72" fill="transparent" />
            {kvacica === k.p && (
              <g className="gu-kvacica"><circle cx={k.x + 26} cy={y + 2} r="14" fill="#1f8a5b" stroke="#fff" strokeWidth="3" />
                <path d={`M${k.x + 19} ${y + 2.5}l5 5 8-9.5`} fill="none" stroke="#fff" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" /></g>
            )}
          </g>
        )
      })}
    </svg>
  )
}

const IkonaGume = ({ boja = '#cbd5e1', v = 46 }) => (
  <svg className="gu-ikona-gume" width={v} height={v} viewBox="0 0 46 46" aria-hidden="true">
    <circle cx="23" cy="23" r="21" fill="#1f2937" /><circle cx="23" cy="23" r="13" fill="none" stroke="#475569" strokeWidth="5" strokeDasharray="3 3" />
    <circle cx="23" cy="23" r="8" fill={boja} /></svg>
)

// Položaj mobitela. DEMO ga ne traži (poslužitelj stavlja posjetitelja u dvorište demo radione).
// `pitaj` = smije li preglednik pitati za dopuštenje (djelatnik da; voditelja ne gnjavimo).
async function polozajMobitela(pitaj) {
  if (DEMO || !navigator.geolocation) return null
  if (!pitaj) {
    try {
      const d = await navigator.permissions.query({ name: 'geolocation' })
      if (d.state !== 'granted') return null
    } catch (e) { return null }
  }
  return new Promise((gotovo) => {
    navigator.geolocation.getCurrentPosition(
      (p) => gotovo({ lat: p.coords.latitude, lon: p.coords.longitude, tocnost: p.coords.accuracy }),
      () => gotovo(null),
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 20000 })
  })
}

export default function GumeUzVozilo({ pocetniGb = '', kaoDjelatnik = false }) {
  const { t, jezik } = useT()
  const { korisnik } = useAuth()
  // `pregled` = voditelj gleda točno ono što vidi djelatnik u dvorištu radione (ništa se ne sprema)
  const pregled = kaoDjelatnik && korisnik?.uloga === 'voditelj'
  const puni = !pregled && ['voditelj', 'poslovodja'].includes(korisnik?.uloga)
  // otkud je položaj/km i oznaku „bez provjere" vidi SAMO voditelj (djelatnicima se to ni ne šalje)
  const izvor = !pregled && korisnik?.uloga === 'voditelj'
  const [ekran, setEkran] = useState('popis')          // popis | vozilo | spremljeno
  const [popis, setPopis] = useState(null)             // {stanje, vozila, boje}
  const [q, setQ] = useState('')
  const [v, setV] = useState(null)                     // otvoreno vozilo
  const [odabrana, setOdabrana] = useState('')
  const [skladiste, setSkladiste] = useState(null)
  const [trazi, setTrazi] = useState('')
  const [kamo, setKamo] = useState('')
  const [mjeri, setMjeri] = useState(null)             // broj dok je mjerenje otvoreno
  const [gotovo, setGotovo] = useState(null)
  const [sek, setSek] = useState(0)
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [uredjujem, setUredjujem] = useState(null)     // {osovine:[], rezerve} dok se mijenja shema osovina
  const crtezRef = useRef(null)

  const broj = (n, dec = 0) => Number(n).toLocaleString(jezik === 'en' ? 'en-GB' : 'hr-HR', { minimumFractionDigits: dec, maximumFractionDigits: dec })
  const mmTxt = (n) => t('Gume.mm', { n: broj(n, 1) })
  const kadTxt = (iso) => {      // vrijeme s poslužitelja (UTC) → lokalno, dd.mm. hh:mm
    const d = new Date(iso)
    if (Number.isNaN(d.getTime())) return ''
    const dva = (n) => String(n).padStart(2, '0')
    return `${dva(d.getDate())}.${dva(d.getMonth() + 1)}. ${dva(d.getHours())}:${dva(d.getMinutes())}`
  }
  const boje = v?.boje || popis?.boje || { crveno: 3, zuto: 6 }

  const ucitajPopis = async () => {
    setGreska('')
    try {
      if (puni) {
        const r = await api.gumeSvaVozila()
        setPopis({ stanje: 'sve', ...r })
      } else {
        setPopis(await api.gumeBlizu(pregled ? null : await polozajMobitela(true), pregled))
      }
    } catch (e) { setGreska(e.message); setPopis((p) => p || { stanje: 'ok', vozila: [] }) }
  }
  const ucitajSkladiste = () => api.gume({ status: 'skladiste' }).then((d) => setSkladiste(d.gume)).catch(() => setSkladiste([]))
  const ucitajVozilo = async (gb) => {
    const x = await api.gumeVoziloUz(gb, pregled ? null : await polozajMobitela(!puni), pregled)
    setV(x)
    return x
  }
  const otvori = async (gb) => {
    setRadi(true); setGreska('')
    try {
      await ucitajVozilo(gb)
      setOdabrana(''); setKamo(''); setMjeri(null); setTrazi(''); setUredjujem(null)
      setEkran('vozilo')
      ucitajSkladiste()
      window.scrollTo(0, 0)
    } catch (e) { setGreska(e.message); ucitajPopis() }
    setRadi(false)
  }

  useEffect(() => { ucitajPopis().then(() => { if (pocetniGb) otvori(pocetniGb) }) }, []) // eslint-disable-line react-hooks/exhaustive-deps
  // položaji vozila još nisu stigli na poslužitelj → pokušaj ponovno za 20 s
  useEffect(() => {
    if (popis?.stanje !== 'ucitavanje') return undefined
    const id = setTimeout(ucitajPopis, 20000)
    return () => clearTimeout(id)
  }, [popis]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (!poruka) return undefined
    const id = setTimeout(() => setPoruka(''), 3500)
    return () => clearTimeout(id)
  }, [poruka])
  // odbrojavanje za „Poništi"
  useEffect(() => {
    if (ekran !== 'spremljeno' || sek <= 0) return undefined
    const id = setTimeout(() => setSek((s) => s - 1), 1000)
    return () => clearTimeout(id)
  }, [ekran, sek])

  const naPoz = v && odabrana ? v.gume[odabrana] : null
  const prijedlogKamo = (g) => (g?.dubina_mm == null ? 'skladiste' : g.dubina_mm < 2 ? 'otpis' : g.dubina_mm <= 4.5 ? 'protektiranje' : 'skladiste')
  const odaberiKotac = (p) => {
    if (odabrana === p) { setOdabrana(''); return }
    const g = v.gume[p]
    setOdabrana(p); setKamo(prijedlogKamo(g)); setMjeri(null); setTrazi(''); setGreska('')
    if (!SIROKO()) setTimeout(() => crtezRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 60)
  }

  // gume iz skladišta: iste dimenzije kao guma na toj poziciji (ili ostale na vozilu) idu prve
  const ponuda = useMemo(() => {
    if (!skladiste || !v) return []
    const dim = naPoz?.dimenzija || Object.values(v.gume).map((g) => g.dimenzija).find(Boolean) || ''
    const f = trazi.trim().toUpperCase()
    return skladiste
      .filter((g) => !f || [g.broj, g.dimenzija, g.marka, g.model].some((x) => String(x || '').toUpperCase().includes(f)))
      .sort((a, b) => (b.dimenzija === dim) - (a.dimenzija === dim) || (b.dubina_mm || 0) - (a.dubina_mm || 0))
  }, [skladiste, v, naPoz, trazi])

  const spremi = async (vrsta, fn, dodatno = {}) => {
    if (pregled) { setGreska(t('GumeV.pregledSamo')); return }
    setRadi(true); setGreska('')
    try {
      const pol = await polozajMobitela(!puni)
      const stara = naPoz ? { ...naPoz } : null
      const r = await fn(pol ? { lat: pol.lat, lon: pol.lon, tocnost: pol.tocnost } : null)
      const pozicija = odabrana
      let novo = v
      try { novo = await ucitajVozilo(v.gb) } catch (e) { /* vozilo je u međuvremenu otišlo — sažetak svejedno pokaži */ }
      setGotovo({ vrsta, pozicija, stara, radnja: r.radnja, gb: v.gb, km: r.km ?? novo.km, kamo, ...dodatno })
      setSek(PONISTI_SEK)
      setEkran('spremljeno')
      ucitajSkladiste()
      window.scrollTo(0, 0)
    } catch (e) { setGreska(e.message) }
    setRadi(false)
  }
  const zamijeni = (g) => spremi('zamjena', (polozaj) => api.zamijeniGumu(v.gb, {
    pozicija: odabrana, nova_id: g.id, stara_kamo: naPoz ? (kamo || 'skladiste') : 'skladiste', polozaj }), { nova: g })
  const samoSkini = () => spremi('skidanje', (polozaj) => api.skiniGumu(naPoz.id, {
    kamo: kamo || 'skladiste', uz_vozilo: true, polozaj }))
  const spremiMjerenje = () => spremi('mjerenje', (polozaj) => api.mjeriGumu(naPoz.id, { dubina_mm: mjeri, polozaj }), { mm: mjeri })

  // slika bočnice → AI pročita → guma se upiše u skladište i odmah montira na odabranu poziciju
  const slikaBocnice = async (datoteka) => {
    if (!datoteka) return
    if (pregled) { setGreska(t('GumeV.pregledSamo')); return }
    setRadi(true); setGreska('')
    try {
      const { foto } = await api.gumaFoto(datoteka)
      const r = await api.procitajGume([foto])
      const p = r.gume?.[0] || {}
      if (!r.ai || !p.broj) throw new Error(t('GumeV.nijeProcitano'))
      const [nova] = await api.unesiGume([{ broj: p.broj, dot: p.dot || null, dimenzija: p.dimenzija || null,
        marka: p.marka || null, model: p.model || null, protektirana: !!p.protektirana, foto }])
      setRadi(false)
      await zamijeni(nova)
      return
    } catch (e) { setGreska(e.message) }
    setRadi(false)
  }

  const ponisti = async () => {
    if (!gotovo?.radnja) return
    setRadi(true)
    try {
      await api.ponistiGume(gotovo.radnja)
      try { await ucitajVozilo(gotovo.gb) } catch (e) { /* ništa */ }
      ucitajSkladiste()
      setOdabrana(gotovo.pozicija); setGotovo(null); setEkran('vozilo'); setMjeri(null)
      setPoruka(t('GumeV.ponisteno'))
    } catch (e) { setGreska(e.message); setSek(0) }
    setRadi(false)
  }
  const sljedeci = () => { setGotovo(null); setOdabrana(''); setEkran('vozilo'); window.scrollTo(0, 0) }
  const naPopis = () => { setEkran('popis'); setV(null); setOdabrana(''); setGotovo(null); ucitajPopis() }

  // ── popis vozila ──────────────────────────────────────────────────────────
  const vozila = (popis?.vozila || []).filter((x) => {
    const f = q.trim().toUpperCase()
    return !f || [x.gb, x.reg, x.vozilo].some((y) => String(y || '').toUpperCase().includes(f))
  })
  const vrstaTxt = (x) => String(x.vrsta || '').toLowerCase()
  const znacka = (x) => (x.za_zamjenu ? <span className="gu-znacka gu-lose">{t('GumeV.zaZamjenu', { n: x.za_zamjenu })}</span>
    : x.uskoro ? <span className="gu-znacka gu-uskoro">{t('GumeV.uskoro', { n: x.uskoro })}</span> : null)
  const gdjeTxt = (x) => {     // samo voditelj (djelatnici `polozaj` ni ne dobivaju)
    if (!izvor) return ''
    const p = x.polozaj
    if (!p) return t('GumeV.gdje.nepoznato')
    if (p.izvor === 'kamion') return t('GumeV.gdje.kamion', { gb: p.kamion })
    if (p.izvor === 'dvoriste') return t('GumeV.gdje.dvoriste')
    return t('GumeV.gdje.gps') + (p.vrijeme ? ' · ' + kadTxt(p.vrijeme) : '')
  }
  const podnaslov = (x) => [x.kamion && t('GumeV.prikopcanaNa', { gb: x.kamion }), x.vozilo, x.reg].filter(Boolean).join(' · ')

  const Popis = (
    <aside className="gu-stupac gu-popis">
      {!puni && <div className="gu-nadnaslov">{popis?.stanje === 'sve' ? t('GumeV.svaVozila') : t('GumeV.okoTebe')}</div>}
      {(puni || (popis?.vozila || []).length > 6) && (
        <input className="gu-trazi" inputMode="search" placeholder={t('GumeV.traziVozilo')} value={q} onChange={(e) => setQ(e.target.value)} />
      )}
      {popis === null && <Spinner />}
      {popis?.stanje === 'bez_lokacije' && (
        <div className="gu-kartica gu-poruka">
          <div className="gu-poruka-ikona" aria-hidden="true">📍</div>
          <div><p>{t('GumeV.ukljuciLokaciju')}</p>
            <button className="gu-gumb gu-glavni" onClick={ucitajPopis}>{t('GumeV.pokusajPonovno')}</button></div>
        </div>
      )}
      {popis?.stanje === 'ucitavanje' && <div className="gu-kartica gu-poruka"><Spinner /><p>{t('GumeV.ucitavam')}</p></div>}
      {popis && ['ok', 'sve'].includes(popis.stanje) && !vozila.length && (
        <div className="gu-kartica gu-poruka">
          <div className="gu-poruka-ikona" aria-hidden="true">🚚</div>
          <div><p>{q ? t('GumeV.nemaZaUpit') : puni ? t('GumeV.nemaVozila') : t('GumeV.nemaOkoTebe')}</p>
            {!q && !puni && <p className="gu-sitno">{t('GumeV.javiPoslovodji')}</p>}
            <button className="gu-gumb gu-sporedni" onClick={ucitajPopis}>{t('GumeV.osvjezi')}</button></div>
        </div>
      )}
      {vozila.map((x, i) => (i === 0 && !puni && !q ? (
        <button key={x.gb} className={'gu-junak' + (v?.gb === x.gb ? ' gu-akt' : '')} disabled={radi} onClick={() => otvori(x.gb)}>
          <div className="gu-junak-gb">GB {x.gb} <span>· {vrstaTxt(x)}</span></div>
          <div className="gu-junak-pod">{podnaslov(x)}</div>
          {x.km != null && <div className="gu-junak-km">{t('Gume.kmN', { n: broj(x.km) })}</div>}
          <div className={'gu-junak-stanje' + (x.za_zamjenu ? '' : x.uskoro ? ' gu-uskoro' : ' gu-dobro')}>
            {x.za_zamjenu ? <><i />{t('GumeV.zaZamjenu', { n: x.za_zamjenu })}</>
              : x.uskoro ? t('GumeV.uskoro', { n: x.uskoro }) : x.gume ? t('GumeV.sveURedu') : t('GumeV.nemaUpisanih')}
          </div>
          <div className="gu-junak-crtez"><VoziloSvg shema={x} gume={x.mm} boje={boje} mini /></div>
          <div className="gu-junak-otvori">{t('GumeV.otvori')} →</div>
        </button>
      ) : (
        <button key={x.gb} className={'gu-red' + (v?.gb === x.gb ? ' gu-akt' : '')} disabled={radi} onClick={() => otvori(x.gb)}>
          <div className="gu-red-crtez"><VoziloSvg shema={x} gume={x.mm} boje={boje} mini /></div>
          <div className="gu-red-tekst"><b>GB {x.gb}</b> · {vrstaTxt(x)}
            <div className="gu-sitno">{podnaslov(x)}</div>
            {izvor && <div className="gu-sitno">{gdjeTxt(x)}</div>}
            {znacka(x) && <div style={{ marginTop: 6 }}>{znacka(x)}</div>}
          </div>
        </button>
      )))}
      {popis && !puni && popis.stanje === 'ok' && vozila.length > 0 && (
        <button className="gu-gumb gu-sporedni" style={{ marginTop: 4 }} onClick={ucitajPopis}>{t('GumeV.osvjezi')}</button>
      )}
    </aside>
  )

  // ── vozilo + kotač ────────────────────────────────────────────────────────
  const par = v ? (v.kompozicija?.kamion || v.kompozicija?.prikolica) : null
  const kmTxt = v && v.km != null ? t('Gume.kmN', { n: broj(v.km) })
    + (v.izvor && v.km_izvor ? ' · ' + t('GumeV.km.' + v.km_izvor) : '') : ''
  const povPoz = v && odabrana ? v.povijest.filter((x) => x.pozicija === odabrana) : []
  const Povijest = ({ stavke, sPozicijom }) => (
    <ol className="gu-povijest">
      {stavke.map((x) => (
        <li key={x.id} className={'gu-pov-' + x.vrsta}><i />
          <div><b>{t('Gume.dog.' + x.vrsta)}</b>{sPozicijom && x.pozicija ? ' · ' + nazivPozicije(t, x.pozicija) : ''}
            {x.broj ? ' · ' + x.broj : ''}{x.dubina_mm != null ? ' · ' + mmTxt(x.dubina_mm) : ''}{x.napomena ? ' · ' + x.napomena : ''}
            <div className="gu-sitno">{hrDatum(String(x.kreiran).slice(0, 10))}
              {x.km != null ? ' · ' + t('Gume.kmN', { n: broj(x.km) }) + (x.km_izvor ? ' (' + t('GumeV.km.' + x.km_izvor) + ')' : '') : ''}
              {x.autor ? ' · ' + x.autor : ''}{x.bez_provjere ? ' · ' + t('GumeV.bezProvjere') : ''}</div></div>
        </li>
      ))}
    </ol>
  )

  const Sredina = v && (
    <main className={'gu-stupac gu-sredina' + (odabrana ? ' gu-ima-kotac' : '')}>
      <div className="gu-vozilo-gl">
        <button className="gu-natrag" onClick={naPopis} aria-label={t('GumeV.natrag')}>‹</button>
        <div className="gu-vozilo-naslov"><h2>GB {v.gb} <span>{String(v.vrsta || '').toLowerCase()}</span></h2>
          <div className="gu-sitno">{[v.vozilo, v.reg].filter(Boolean).join(' · ')}</div>
          {kmTxt && <div className="gu-sitno">{kmTxt}</div>}</div>
        {v.michelin && !DEMO && <MichelinOznaka m={v.michelin} />}
      </div>
      {par && (
        <div className="gu-par" data-i={v.prikljucno ? 1 : 0}><i />
          <button className={v.prikljucno ? '' : 'gu-akt'} disabled={radi} onClick={() => v.prikljucno && otvori(par)}>
            {t('GumeV.vucnoVozilo')} GB {v.prikljucno ? par : v.gb}</button>
          <button className={v.prikljucno ? 'gu-akt' : ''} disabled={radi} onClick={() => !v.prikljucno && otvori(par)}>
            {t('GumeV.prikljucno')} GB {v.prikljucno ? v.gb : par}</button>
        </div>
      )}
      <div className="gu-crtez" ref={crtezRef}>
        <VoziloSvg shema={v} gume={v.gume} boje={boje} odabrana={odabrana} onKotac={odaberiKotac}
          izrez={odabrana && !odabrana.startsWith('R') && !SIROKO() ? odabrana : null} />
      </div>
      {v.rezerve > 0 && (
        <div className="gu-rezerve">
          {Array.from({ length: v.rezerve }, (_, i) => `R${i + 1}`).map((p) => {
            const mm = dubinaNa(v.gume, p)
            const st = stanjeSare(mm, boje, mm !== undefined)
            return (
              <button key={p} className={'gu-rezerva' + (odabrana === p ? ' gu-akt' : '')} style={{ borderColor: BOJA[st] }} onClick={() => odaberiKotac(p)}>
                <IkonaGume v={30} boja={BOJA[st]} /> {nazivPozicije(t, p)} · {mm === undefined ? t('GumeV.bezGume') : mm == null ? '?' : mmTxt(mm)}
              </button>
            )
          })}
        </div>
      )}
      <div className="gu-legenda">
        <span><i style={{ background: BOJA.dobro }} />{t('GumeV.leg.dobro')}</span>
        <span><i style={{ background: BOJA.uskoro }} />{t('GumeV.leg.uskoro')}</span>
        <span><i style={{ background: BOJA.zamijeni }} />{t('GumeV.leg.zamijeni')}</span>
        <small>{t('GumeV.leg.opis')}</small>
      </div>
      {!odabrana && <div className="gu-dodirni"><span aria-hidden="true">👆</span>{t('GumeV.dodirniKotac')}</div>}
      {v.izvan_sheme?.length > 0 && <div className="gu-sitno">{t('Gume.izvanSheme')}: {v.izvan_sheme.map((g) => `${g.pozicija} ${g.broj}`).join(', ')}</div>}
      {!odabrana && (
        <div className="gu-sitno gu-shema-red">{t('Gume.naVozilu', { n: Object.keys(v.gume).length, u: v.pozicije.length })} ·{' '}
          <button className="btn-link" onClick={() => setUredjujem(uredjujem ? null : { osovine: [...v.osovine], rezerve: v.rezerve })}>{t('Gume.promijeniShemu')}</button>
          {v.zadana ? ' (' + t('Gume.zadanaShema') + ')' : ''}</div>
      )}
      {uredjujem && !odabrana && (
        <div className="gm-obrazac">
          <div className="btn-red" style={{ flexWrap: 'wrap' }}>
            {uredjujem.osovine.map((o, i) => (
              <button key={i} className="btn mali sekund" onClick={() => setUredjujem({ ...uredjujem,
                osovine: uredjujem.osovine.map((x, j) => (j === i ? (x === 'S' ? 'T' : 'S') : x)) })}>
                {t('Gume.osovinaKratko', { n: i + 1 })}: {o === 'T' ? t('Gume.udvojene') : t('Gume.jednostruke')}</button>
            ))}
            <button className="btn mali sekund" onClick={() => setUredjujem({ ...uredjujem, osovine: [...uredjujem.osovine, 'S'] })}>+ {t('Gume.osovina')}</button>
            {uredjujem.osovine.length > 1 && <button className="btn mali sekund" onClick={() => setUredjujem({ ...uredjujem, osovine: uredjujem.osovine.slice(0, -1) })}>− {t('Gume.osovina')}</button>}
            <label className="pv-samo">{t('Gume.rezerve')}
              <select value={uredjujem.rezerve} onChange={(e) => setUredjujem({ ...uredjujem, rezerve: Number(e.target.value) })}>
                {[0, 1, 2].map((n) => <option key={n} value={n}>{n}</option>)}
              </select></label>
          </div>
          <button className="btn mali" disabled={radi} onClick={async () => {
            if (pregled) { setGreska(t('GumeV.pregledSamo')); return }
            setRadi(true); setGreska('')
            try {
              await api.gumeShema(v.gb, { osovine: uredjujem.osovine.join(','), rezerve: uredjujem.rezerve })
              await ucitajVozilo(v.gb); setUredjujem(null)
            } catch (e) { setGreska(e.message) }
            setRadi(false)
          }}>{t('Gume.spremi')}</button>
        </div>
      )}
    </main>
  )

  const Kotac = v && odabrana && (
    <div className="gu-kartica gu-list" key={v.gb + odabrana}>
      <div className="gu-hvat" />
      <div className="gu-list-gl">
        <div><div className="gu-nadnaslov">GB {v.gb} · {String(v.vrsta || '').toLowerCase()}</div><h3>{nazivPozicije(t, odabrana)}</h3></div>
        <button className="gu-x" onClick={() => setOdabrana('')} aria-label={t('GumeV.zatvori')}>×</button>
      </div>
      {naPoz ? (() => {
        const st = stanjeSare(naPoz.dubina_mm, boje, true)
        const presla = v.km != null && naPoz.km_montaze != null && v.km >= naPoz.km_montaze ? v.km - naPoz.km_montaze : null
        return (
          <div className="gu-trenutna"><IkonaGume />
            <div className="gu-trenutna-tekst"><b>{[naPoz.marka, naPoz.model].filter(Boolean).join(' ') || t('GumeV.guma')}{naPoz.dimenzija ? ' · ' + naPoz.dimenzija : ''}</b>
              <div className="gu-sitno">{t('GumeV.br', { b: naPoz.broj })}{naPoz.protektirana ? ' · ' + t('Gume.protektiranaN', { n: naPoz.protektirana_puta || 1 }) : ''}</div>
              <div className="gu-mjerac" style={{ '--c': BOJA[st] }}>
                <div className="gu-mjerac-gl"><span>{t('GumeV.dubinaSare')}</span>
                  <b style={{ color: TEKST[st] }}>{naPoz.dubina_mm == null ? '?' : mmTxt(naPoz.dubina_mm)}</b></div>
                <div className="gu-traka"><i style={{ '--w': Math.min(100, ((naPoz.dubina_mm || 0) / 16) * 100) + '%' }} /></div>
              </div>
              <div className="gu-sitno">{[naPoz.od && t('GumeV.naVoziluOd', { d: hrDatum(String(naPoz.od).slice(0, 10)) }),
                presla != null && t('GumeV.presla', { n: broj(presla) })].filter(Boolean).join(' · ')}</div>
            </div>
          </div>
        )
      })() : (
        <div className="gu-trenutna"><div><b>{t('GumeV.prazno')}</b><div className="gu-sitno">{t('GumeV.praznoOpis')}</div></div></div>
      )}
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      {v.izvor && <p className="gu-napomena">{t('GumeV.voditeljNapomena')}</p>}

      <div className="gu-odjeljak">{naPoz ? t('GumeV.zamijeniDodirni') : t('GumeV.montirajDodirni')}</div>
      {skladiste && skladiste.length > 4 && (
        <input className="gu-trazi" placeholder={t('GumeV.traziGumu')} value={trazi} onChange={(e) => setTrazi(e.target.value)} />
      )}
      <div className="gu-gume">
        {skladiste === null && <Spinner />}
        {ponuda.slice(0, trazi ? 20 : 4).map((g) => (
          <button key={g.id} className="gu-guma-gumb" disabled={radi} onClick={() => zamijeni(g)}>
            <IkonaGume v={40} boja={g.protektirana ? '#d97706' : '#1d4ed8'} />
            <div className="gu-guma-tekst">
              <div className="gu-guma-red"><b>{[g.marka, g.model].filter(Boolean).join(' ') || g.broj}</b>
                <span className={'gu-oznaka' + (g.protektirana ? ' gu-prot' : '')}>
                  {g.protektirana ? t('GumeV.protektirana') : t('GumeV.nova')}{g.dubina_mm != null ? ' · ' + mmTxt(g.dubina_mm) : ''}</span></div>
              <div className="gu-sitno">{[g.dimenzija, t('GumeV.br', { b: g.broj })].filter(Boolean).join(' · ')}</div></div>
          </button>
        ))}
        {skladiste && !ponuda.length && <div className="gu-sitno">{t('Gume.nemaUSkladistu')}</div>}
        {skladiste && !trazi && ponuda.length > 4 && <div className="gu-sitno">{t('GumeV.josGuma', { n: ponuda.length - 4 })}</div>}
      </div>
      <label className={'gu-gumb gu-slikaj' + (radi ? ' gu-onemogucen' : '')}>
        📷 {t('GumeV.slikajBocnicu')}
        <input type="file" accept="image/*" capture="environment" hidden disabled={radi}
          onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; slikaBocnice(f) }} />
      </label>

      {naPoz && (
        <>
          <div className="gu-odjeljak">{t('GumeV.staraIdeU')}</div>
          <div className="gu-kamo">
            {['skladiste', 'protektiranje', 'otpis'].map((x) => (
              <button key={x} className={'gu-kamo-gumb' + (kamo === x ? ' gu-akt' : '')} onClick={() => setKamo(x)}>
                {prijedlogKamo(naPoz) === x && <em>{t('GumeV.prijedlog')}</em>}{t('GumeV.kamo.' + x)}</button>
            ))}
          </div>
          <div className="gu-dva">
            <button className="gu-gumb gu-sporedni" disabled={radi} onClick={samoSkini}>{t('GumeV.samoSkini')}</button>
            <button className="gu-gumb gu-sporedni" disabled={radi}
              onClick={() => setMjeri(mjeri == null ? (naPoz.dubina_mm ?? 8) : null)}>{t('GumeV.izmjeriSaru')}</button>
          </div>
          {mjeri != null && (
            <div className="gu-mjeri">
              <div className="gu-nadnaslov">{t('GumeV.izmjerenaSara')}</div>
              <div className="gu-korak">
                <button onClick={() => setMjeri((m) => Math.max(0, Math.round((m - 0.5) * 10) / 10))} aria-label={t('GumeV.manje')}>−</button>
                <b>{mmTxt(mjeri)}</b>
                <button onClick={() => setMjeri((m) => Math.min(30, Math.round((m + 0.5) * 10) / 10))} aria-label={t('GumeV.vise')}>+</button>
              </div>
              <div className="gu-fino">
                <button onClick={() => setMjeri((m) => Math.max(0, Math.round((m - 0.1) * 10) / 10))}>− 0,1</button>
                <button onClick={() => setMjeri((m) => Math.min(30, Math.round((m + 0.1) * 10) / 10))}>+ 0,1</button>
              </div>
              <button className="gu-gumb gu-glavni" disabled={radi} onClick={spremiMjerenje}>{t('GumeV.spremiMjerenje')}</button>
            </div>
          )}
        </>
      )}
      {povPoz.length > 0 && (<><div className="gu-odjeljak">{t('Gume.povijest')}</div><Povijest stavke={povPoz.slice(0, 8)} /></>)}
    </div>
  )

  const Desno = v && (
    <section className="gu-stupac gu-desno">
      {Kotac || (
        <>
          <div className="gu-kartica gu-samo-siroko">
            <div className="gu-nadnaslov">{t('GumeV.pregled')}</div>
            <p className="gu-pregled">{t('Gume.naVozilu', { n: Object.keys(v.gume).length, u: v.pozicije.length })}</p>
            <div className="gu-dodirni" style={{ justifyContent: 'flex-start' }}><span aria-hidden="true">👆</span>{t('GumeV.dodirniKotac')}</div>
          </div>
          {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
          {v.povijest.length > 0 && (
            <div className="gu-kartica gu-samo-siroko"><h3 className="gu-h3">{t('GumeV.povijestVozila')}</h3>
              <Povijest stavke={v.povijest.slice(0, 8)} sPozicijom /></div>
          )}
        </>
      )}
    </section>
  )

  // ── spremljeno ────────────────────────────────────────────────────────────
  const Spremljeno = gotovo && v && (
    <div className="gu-spremljeno">
      <div className="gu-spr">
        <div className="gu-spr-gl"><div className="gu-nadnaslov">GB {gotovo.gb}</div><h2>{t('GumeV.spremljeno')}</h2></div>
        {!gotovo.pozicija.startsWith('R') && (
          <div className="gu-spr-crtez">
            <VoziloSvg shema={v} gume={v.gume} boje={boje} izrez={gotovo.pozicija} kvacica={gotovo.pozicija}
              kotrljaj={gotovo.vrsta === 'zamjena' ? gotovo.pozicija : null} />
          </div>
        )}
        <div className="gu-spr-redci">
          {gotovo.stara && gotovo.vrsta !== 'mjerenje' && (
            <div className="gu-spr-red"><div className="gu-spr-ik gu-c">↓</div>
              <div>{t('GumeV.skinuto')}: {[gotovo.stara.marka, gotovo.stara.model].filter(Boolean).join(' ') || gotovo.stara.broj}
                {gotovo.stara.dubina_mm != null ? ' · ' + mmTxt(gotovo.stara.dubina_mm) : ''} → {t('GumeV.kamo.' + (gotovo.kamo || 'skladiste'))}</div></div>
          )}
          {gotovo.vrsta === 'zamjena' && (
            <div className="gu-spr-red"><div className="gu-spr-ik gu-z">↑</div>
              <div>{t('GumeV.montirano')}: {[gotovo.nova.marka, gotovo.nova.model].filter(Boolean).join(' ') || gotovo.nova.broj}
                {gotovo.nova.dubina_mm != null ? ' · ' + mmTxt(gotovo.nova.dubina_mm) : ''}</div></div>
          )}
          {gotovo.vrsta === 'mjerenje' && (
            <div className="gu-spr-red"><div className="gu-spr-ik gu-p">⌀</div><div>{t('GumeV.izmjereno')}: {mmTxt(gotovo.mm)}</div></div>
          )}
          <div className="gu-spr-red"><div className="gu-spr-ik">GB</div><div>GB {gotovo.gb} · {nazivPozicije(t, gotovo.pozicija)}</div></div>
          {gotovo.km != null && <div className="gu-spr-red"><div className="gu-spr-ik">km</div><div>{t('Gume.kmN', { n: broj(gotovo.km) })}</div></div>}
        </div>
        {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
        <div className="gu-spr-gumbi">
          <button className="gu-gumb gu-glavni gu-velik" onClick={sljedeci}>{t('GumeV.sljedeciKotac')}</button>
          <button className="gu-ponisti" disabled={radi || sek <= 0} onClick={ponisti}>
            <svg width="38" height="38" viewBox="0 0 38 38" aria-hidden="true"><circle cx="19" cy="19" r="15" fill="none" stroke="#e3e8ee" strokeWidth="4" />
              {sek > 0 && <circle className="gu-odbroj" cx="19" cy="19" r="15" fill="none" stroke="#1d4ed8" strokeWidth="4" strokeLinecap="round" />}
              <text x="19" y="24" textAnchor="middle" fontSize="14" fontWeight="800" fill="#1d4ed8">{sek > 0 ? sek : ''}</text></svg>
            <span>{t('GumeV.ponisti')}</span>
          </button>
          <button className="gu-gumb gu-sporedni" onClick={naPopis}>{t('GumeV.naPopisVozila')}</button>
        </div>
      </div>
    </div>
  )

  return (
    <div className={'gu gu-e-' + ekran + (odabrana ? ' gu-kotac-otvoren' : '') + (v ? ' gu-ima-vozilo' : '')}>
      {izvor && SIROKO() && <p className="gu-napomena gu-samo-siroko">{t('GumeV.racunaloNapomena')}</p>}
      {ekran === 'popis' && greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      <div className="gu-raspored">
        {Popis}
        {Sredina}
        {Desno}
        {!v && <div className="gu-stupac gu-prazno gu-samo-siroko"><div className="gu-dodirni"><span aria-hidden="true">👈</span>{t('GumeV.odaberiVozilo')}</div></div>}
      </div>
      {ekran === 'spremljeno' && Spremljeno}
      {poruka && <div className="gu-toast">{poruka}</div>}
    </div>
  )
}

// ── Postavke (samo voditelj) ────────────────────────────────────────────────
export function GumePostavke() {
  const { t, jezik } = useT()
  const [p, setP] = useState(null)
  const [greska, setGreska] = useState('')
  const [spremljeno, setSpremljeno] = useState(false)
  const ceka = useRef(null)
  useEffect(() => { api.gumePostavke().then(setP).catch((e) => setGreska(e.message)) }, [])
  const promijeni = (dio) => {
    const novo = { ...p, ...dio }
    if (novo.sara_zuto_mm < novo.sara_crveno_mm) novo.sara_zuto_mm = novo.sara_crveno_mm
    setP(novo); setSpremljeno(false)
    clearTimeout(ceka.current)
    ceka.current = setTimeout(() => {
      api.spremiGumePostavke(novo).then((x) => { setP(x); setSpremljeno(true); setGreska('') }).catch((e) => setGreska(e.message))
    }, 500)
  }
  if (!p) return greska ? <div className="greska">{greska}</div> : <Spinner />
  const mm = (n) => Number(n).toLocaleString(jezik === 'en' ? 'en-GB' : 'hr-HR', { maximumFractionDigits: 1 }) + ' mm'
  const korak = (k, d, lo, hi) => promijeni({ [k]: Math.max(lo, Math.min(hi, Math.round((p[k] + d) * 10) / 10)) })
  const Prekidac = ({ k, tekst }) => (
    <label className="gu-prekidac"><span>{tekst}</span>
      <span className="gu-sw"><input type="checkbox" checked={!!p[k]} onChange={(e) => promijeni({ [k]: e.target.checked })} /><b /></span></label>
  )
  return (
    <div className="gu gu-postavke">
      <div className="gu-kartica">
        <h3 className="gu-h3">{t('GumeV.post.naslov')} <span className="gu-znacka gu-siva">{t('GumeV.post.samoVoditelj')}</span>
          {spremljeno && <span className="gu-znacka gu-zelena">✓ {t('GumeV.post.spremljeno')}</span>}</h3>
        {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
        <p className="gu-sitno">{t('GumeV.post.opis')}</p>
        {!p.pusteno && <p className="gu-napomena">{t('GumeV.post.nijePusteno')}</p>}
        <p><a className="btn mali sekund" href="/gume?kao=djelatnik">{t('GumeV.post.pogledajKao')}</a></p>
        <div className="gu-post-red"><Prekidac k="provjera" tekst={t('GumeV.post.provjera')} /></div>
        <div className="gu-post-red"><div>{t('GumeV.post.kamioni')}: <b>{p.prag_kamion_m} m</b></div>
          <input type="range" min="200" max="500" step="50" value={Math.max(200, Math.min(500, p.prag_kamion_m))} disabled={!p.provjera}
            onChange={(e) => promijeni({ prag_kamion_m: Number(e.target.value) })} aria-label={t('GumeV.post.kamioni')} /></div>
        <div className="gu-post-red"><div>{t('GumeV.post.prikolice')}: <b>{p.prag_prikolica_m} m</b></div>
          <input type="range" min="200" max="500" step="50" value={Math.max(200, Math.min(500, p.prag_prikolica_m))} disabled={!p.provjera}
            onChange={(e) => promijeni({ prag_prikolica_m: Number(e.target.value) })} aria-label={t('GumeV.post.prikolice')} /></div>
        <div className="gu-post-red"><Prekidac k="prikolica_po_kamionu" tekst={t('GumeV.post.poKamionu')} /></div>
        <div className="gu-post-red"><Prekidac k="neprikopcana_dvoriste" tekst={t('GumeV.post.dvoriste')} /></div>
        <div className="gu-post-red">
          <div>{t('GumeV.post.boje')}</div>
          <div className="gu-boje-traka" style={{ '--a': (p.sara_crveno_mm / 16) * 100 + '%', '--b': (p.sara_zuto_mm / 16) * 100 + '%' }} />
          <div className="gu-post-korak"><span>{t('GumeV.post.crveno')}</span>
            <span><button onClick={() => korak('sara_crveno_mm', -0.5, 0.5, 10)} aria-label={t('GumeV.manje')}>−</button><b>{mm(p.sara_crveno_mm)}</b>
              <button onClick={() => korak('sara_crveno_mm', 0.5, 0.5, 10)} aria-label={t('GumeV.vise')}>+</button></span></div>
          <div className="gu-post-korak"><span>{t('GumeV.post.zuto')}</span>
            <span><button onClick={() => korak('sara_zuto_mm', -0.5, 1, 16)} aria-label={t('GumeV.manje')}>−</button><b>{mm(p.sara_zuto_mm)}</b>
              <button onClick={() => korak('sara_zuto_mm', 0.5, 1, 16)} aria-label={t('GumeV.vise')}>+</button></span></div>
        </div>
      </div>
    </div>
  )
}
