// Zajedničke oznake, prijevodi i male komponente.
import { useEffect, useRef, useState } from 'react'
import { GOVOR_JEZIK, useT } from './i18n'
import { api } from './api'

// Tiho automatsko osvježavanje: pozove `ucitaj` svakih `ms` te kad se korisnik
// vrati u aplikaciju (fokus / vidljiva kartica). `ucitaj` ne mora biti stabilan.
export function useAutoOsvjezi(ucitaj, ms = 20000) {
  const ref = useRef(ucitaj)
  ref.current = ucitaj
  useEffect(() => {
    const zovi = () => { if (!document.hidden) { try { ref.current && ref.current() } catch (e) {} } }
    const t = setInterval(zovi, ms)
    document.addEventListener('visibilitychange', zovi)
    window.addEventListener('focus', zovi)
    return () => {
      clearInterval(t)
      document.removeEventListener('visibilitychange', zovi)
      window.removeEventListener('focus', zovi)
    }
  }, [ms])
}

// Gumb za diktiranje (govor → tekst) preko ugrađenog prepoznavanja u pregledniku.
// onTekst(prepoznatiTekst) — pozivatelj odlučuje hoće li dopisati ili zamijeniti.
export function MikrofonGumb({ onTekst, naslov }) {
  const { t, jezik } = useT()
  const [slusa, setSlusa] = useState(false)
  const recRef = useRef(null)
  const naziv = naslov || t('mik.diktiraj')
  const Podrzano = typeof window !== 'undefined' && (window.SpeechRecognition || window.webkitSpeechRecognition)
  if (!Podrzano) return null

  const kreni = () => {
    if (slusa) { recRef.current && recRef.current.stop(); return }
    const R = window.SpeechRecognition || window.webkitSpeechRecognition
    const rec = new R()
    rec.lang = GOVOR_JEZIK[jezik] || 'hr-HR'
    rec.interimResults = false
    rec.continuous = false
    rec.onresult = (e) => {
      const t = Array.from(e.results).map((r) => r[0].transcript).join(' ').trim()
      if (t) onTekst(t)
    }
    rec.onerror = () => setSlusa(false)
    rec.onend = () => setSlusa(false)
    recRef.current = rec
    setSlusa(true)
    try { rec.start() } catch (_) { setSlusa(false) }
  }

  return (
    <button type="button" className={`mik ${slusa ? 'sluša' : ''}`} onClick={kreni} title={naziv} aria-label={naziv}>
      {slusa ? '⏹' : '🎤'}
    </button>
  )
}

// Razine hitnosti prijave — prikazuju se kroz t('hitnost.<ključ>'), ovdje su samo ključevi.
export const HITNOST = { niska: 1, srednja: 2, visoka: 3 }

// Predefinirane kategorije operacija (može se utipkati i vlastita)
export const KATEGORIJE = [
  'MOTOR', 'MJENJAČ', 'DIFERENCIJAL', 'PNEUMATIKA', 'ELEKTRIKA', 'KOTAČI',
  'BLATOBRANI 1. OSOVINA', 'KOČNICE 2. OSOVINA', 'IZRADA HIDRAULIČNIH CRIJEVA', 'SERVIS', 'PODMAZIVANJE', 'NADOGRADNJA',
  'LIMARIJA', 'SUSTAV UPRAVLJANJA', 'KLIMA', 'RETARDER', 'DIJAGNOSTIKA-ELEKTRIKA', 'BRAVARIJA',
  'LIMOVI PODA ŠLEPE', 'BOČNA ZAŠTITA I BRANIK', 'PREDNJA STRANICA', 'ŠASIJA', 'JASTUCI I ŠTICE', 'BOJANJE',
  'GLAVČINE KOTAČA', 'HIDRAULIKA', 'DIJELOVI DIZALICE', 'DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI', 'GORIVO', 'GETRIBA',
  'REPARATURA SEDLA, VUČNE KUKE, RUDE', 'MATERIJAL ZA TEREN', 'KOČNICE 3. OSOVINA', 'BLATOBRANI 3. OSOVINA', 'REPARATURA ČELJUSTI', 'BOJANJE 2',
  'VANJSKI RADOVI', 'PRIJEVOZ VOZILA', 'Teren', 'DIFERENCIJAL 2. OSOVINA', 'Škare za dizalice', 'HIDRAULIKA 3',
  'Brzi posmaci jastuka štica', 'WEBASTO I GRIJANJE', 'Razvodnici hidraulični', 'Čišćenje radionice',
  'Prikopčavanje, otkopčavanje, dovažanje i odvažanje', 'RAZNO',
  'Gablec', 'LIMARIJA2', 'LIMARIJA3', 'LIMARIJA4', 'BLATOBRANI 2. OSOVINA', 'Blombiranje hidrauličnih ventila',
  'PODEŠAVANJE VENTILA MOTORA', 'HIDRAULIKA 2', 'DIJAGNOSTIKA ELEKTRIKA 2', 'RAZNO 2', 'JASTUCI I ŠTICE 2', 'Bravarija 2',
  'Elektrika 2', 'KOČNICE 1. OSOVINA', 'BOČNA ZAŠTITA I BRANIK 2', 'DIJELOVI DIZALICE 2', 'DIJELOVI OVJESA 2. OSOVINA', 'ŠASIJA 2',
  'KOTAČI 2. OSOVINA', 'DIJELOVI OVJESA 3. OSOVINA', 'ŠASIJA 3', 'BOČNA ZAŠTITA', 'DIJELOVI OVJESA, GIBNJEVI, ZRAČNI JASTUCI 2', 'RAZNO 3',
  'HLADNJAK VODE I INTERCOOLER', 'REZERVOARI', 'Odlazak na teren', 'KONTROLA KOČNICA I KLOBNI', 'MOTOR 2', 'TEREN Bad Soden',
  'AUSPUH-ISPUŠNI SUSTAV', 'AD-BLUE', 'POSLOVOĐE', 'KONTROLA ISPRAVNOSTI', 'RAZNO 4', 'ABS/EBS',
  'akumulatori', 'RETROVIZORI', 'REGISTRACIJA', 'vulkanizer', 'RAD U RADIONI VRBOVEC', 'GETRIBA DEMONTAŽA/MONTAŽA',
  'LJEPLJENJE BROJEVA', 'DIJELOVI DIZALICE 3', 'PNEUMATIKA 2', 'KONTROLA DPF FILTERA', 'SOBA 1', 'SOBA 2',
  'SOBA 3', 'SOBA 4', 'SOBA 5', 'SOBA 6', 'SOBA 7', 'SOBA 8', 'SOBA 9',
  'ČIŠĆENJE BREZANI', 'ČIŠĆENJE SOBE U PROLAZU', 'ČIŠĆENJE GREDA', 'ČIŠĆENJE CELINE', 'ČIŠĆENJE RADIONA',
  'ČIŠĆENJE UPRAVA', 'ČIŠĆENJE CENTAR STAN', 'OBILAZAK OKO OBJEKTA', 'PRANJE VEŠA', 'OPIK', 'KAMERE',
  'ČIŠĆENJE KAMIONA', 'ČIŠĆENJE PARKINGA STROJEM', 'ČIŠĆENJE MALOG AUTA', 'SOBA 10', 'SOBA 11', 'SOBA 12',
  'KONTROLA KOMPRESORA, TE PO POTREBI REPARATURA', 'ELEKTRIKA 3', 'RADOVI RADIONA OPIK', 'CJELOKUPNA KONTROLA', 'PRANJE VOZILA', 'ŠPUR',
  'ČIŠĆENJE I ZBRINJAVANJE MATERIJALA NAKON ZAVRŠETKA', 'INJEKTORI', 'Gume', 'Kuka za vuču prikolice', 'Pranje hladnjaka',
]

// Vlastite operacije već korištene na nalozima (npr. GIBNJEVI, WhatsApp #1016) —
// dohvaćaju se jednom po učitavanju stranice i pamte; nova vlastita se doda odmah.
let _koristene = null
let _koristeneObecanje = null
function ucitajKoristene() {
  if (_koristene) return Promise.resolve(_koristene)
  if (!_koristeneObecanje) {
    _koristeneObecanje = api.kategorijeKoristene()
      .then((r) => { _koristene = (r && r.kategorije) || []; return _koristene })
      .catch(() => { _koristeneObecanje = null; return [] })
  }
  return _koristeneObecanje
}
// Spoj fiksnog popisa i korištenih naziva (bez duplikata po velikim/malim slovima).
function spojiKategorije(dodatne) {
  const vidjeno = new Set(KATEGORIJE.map((k) => k.toLowerCase()))
  const extra = []
  for (const k of dodatne || []) {
    const kl = (k || '').trim().toLowerCase()
    if (kl && !vidjeno.has(kl)) { vidjeno.add(kl); extra.push(k.trim()) }
  }
  return [...KATEGORIJE, ...extra]
}

// Pretraživi odabir kategorije (utipkaj za filtriranje; može i vlastita).
export function KategorijaPicker({ onOdaberi, placeholder }) {
  const { t } = useT()
  const [q, setQ] = useState('')
  const [fokus, setFokus] = useState(false)
  const [koristene, setKoristene] = useState(_koristene || [])
  useEffect(() => {
    let ziv = true
    ucitajKoristene().then((l) => { if (ziv) setKoristene(l) })
    return () => { ziv = false }
  }, [])
  const sve = spojiKategorije(koristene)
  const upit = q.trim().toLowerCase()
  const filt = upit ? sve.filter((k) => k.toLowerCase().includes(upit)) : sve
  const tocna = sve.some((k) => k.toLowerCase() === upit)
  const odaberi = (k) => {
    onOdaberi(k); setQ(''); setFokus(false)
    // Vlastita operacija se odmah nudi i u idućoj pretrazi (bez osvježavanja stranice).
    const kl = (k || '').trim().toLowerCase()
    if (kl && !sve.some((x) => x.toLowerCase() === kl)) {
      const nova = [...(_koristene || koristene), k.trim()]
      _koristene = nova
      setKoristene(nova)
    }
  }
  return (
    <div style={{ position: 'relative' }}>
      <div className="polje-mik">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onFocus={() => setFokus(true)}
          onBlur={() => setTimeout(() => setFokus(false), 150)}
          placeholder={placeholder || t('kat.dodajte')}
        />
        <MikrofonGumb naslov={t('kat.izgovori')} onTekst={(tekst) => { setQ(tekst); setFokus(true) }} />
      </div>
      {fokus && (
        <div className="kat-lista">
          {filt.map((k) => (
            <div key={k} className="kat-opcija" onMouseDown={() => odaberi(k)}>{k}</div>
          ))}
          {q.trim() && !tocna && (
            <div className="kat-opcija kat-custom" onMouseDown={() => odaberi(q.trim())}>{t('kat.dodaj', { q: q.trim() })}</div>
          )}
          {filt.length === 0 && !q.trim() && (
            <div className="kat-opcija" style={{ color: 'var(--sivo)' }}>{t('kat.nema')}</div>
          )}
        </div>
      )}
    </div>
  )
}

export function Bedz({ vrsta, tekst }) {
  return <span className={`bedz b-${vrsta}`}>{tekst}</span>
}

export function Spinner() {
  return (
    <div className="centar">
      <div className="spinner" />
    </div>
  )
}

export function Prazno({ emo = '📭', tekst }) {
  return (
    <div className="prazno">
      <span className="emo">{emo}</span>
      {tekst}
    </div>
  )
}

export function datum(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleDateString('hr-HR', { day: '2-digit', month: '2-digit', year: 'numeric' })
}
export function datumVrijeme(iso) {
  if (!iso) return '—'
  const d = new Date(iso)
  return d.toLocaleString('hr-HR', { day: '2-digit', month: '2-digit', year: 'numeric', hour: '2-digit', minute: '2-digit' })
}

export function voziloLabel(v) {
  if (!v) return '—'
  const dodatak = [v.marka, v.registracija].filter(Boolean).join(' · ')
  return dodatak ? `${v.gb} (${dodatak})` : v.gb
}
