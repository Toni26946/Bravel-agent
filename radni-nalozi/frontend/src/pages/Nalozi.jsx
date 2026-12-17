import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { MobFilteri } from '../mobilno'
import { api } from '../api'
import { useAuth } from '../auth'
import { useT } from '../i18n'
import { Bedz, MikrofonGumb, Prazno, Spinner, datum, useAutoOsvjezi, voziloLabel } from '../ui'
import { ValjciBedz } from './NalogDetalj'
import ZadnjiVozac from '../ZadnjiVozac'

// bez kvačica + mala slova — pretraga neosjetljiva na dijakritike
const _norm = (s) => (s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')

const FILTERI = [
  { k: '', lk: 'filter.sve' },
  { k: 'otvoren', lk: 'filter.otvoreni' },
  { k: 'u_radu', lk: 'filter.uradu' },
  { k: 'gotov', lk: 'filter.gotovi' },
  { k: 'zatvoren', lk: 'filter.zatvoreni' },
]

// Životni ciklus naloga kao razine; „čeka dijelove" ide uz „u radu".
const RAZINA = { otvoren: 1, u_radu: 2, ceka_dijelove: 2, gotov: 3, zatvoren: 4 }
const RAZINA_FILTERA = { otvoren: 1, u_radu: 2, gotov: 3, zatvoren: 4 }

// ⚠ Spori nalozi (#760, Veljko): backend procijeni aktivne naloge na kojima se dugo ništa ne
// radi (`n.sporo`). Crveno = alarm, narančasto = upozorenje. Filtar „⚠ Spori" ih skupi,
// najgori prvi.
const BOJA_SPORO = { alarm: '#d32f2f', upozorenje: '#ed6c02' }
const tezinaSporo = (n) => (n.sporo ? (n.sporo.razina === 'alarm' ? 2 : 1) : 0)
// „Natrag" s naloga vraća na ISTI prikaz popisa (#762, Veljko 13.12.2026.: iz „⚠ Spori" ga je
// vraćalo na sve naloge). Filtar i pretraga se pamte dok je kartica otvorena, a položaj popisa
// se zapamti pri otvaranju naloga i vrati kad se popis ponovno učita.
const POPIS_KLJUC = 'rn-nalozi-popis'
function citajPopis() {
  try { return JSON.parse(sessionStorage.getItem(POPIS_KLJUC) || 'null') || {} } catch { return {} }
}
function pisiPopis(v) {
  try { sessionStorage.setItem(POPIS_KLJUC, JSON.stringify({ ...citajPopis(), ...v })) } catch { /* nema spremišta */ }
}
// Na računalu se pomiče okvir .sadrzaj, na mobitelu i cijela stranica — pamte se oba.
function zapamtiSkrol() {
  const el = document.querySelector('.sadrzaj')
  return { w: window.scrollY || 0, s: el ? el.scrollTop : 0 }
}
function vratiSkrol(poz) {
  const postavi = () => {
    const el = document.querySelector('.sadrzaj')
    if (el) el.scrollTop = poz.s
    window.scrollTo(0, poz.w)
  }
  requestAnimationFrame(() => { postavi(); setTimeout(postavi, 60) })
}

function tekstSporo(t, s) {
  if (s.razlog === 'nije_poceo') return '🔴 ' + t('Spori.nijePoceo', { n: s.dana_otvoren })
  if (s.razlog === 'dugo') return '⏳ ' + t('Spori.dugo', { n: s.dana_otvoren })
  return (s.razina === 'alarm' ? '🔴 ' : '⚠ ') + t('Spori.bezRada', { n: Math.floor((s.sati_bez_rada || 0) / 24) })
}

export default function Nalozi() {
  const { korisnik } = useAuth()
  const { t } = useT()
  const nav = useNavigate()
  const [lista, setLista] = useState(null)
  const [spremljeno] = useState(citajPopis)   // prikaz popisa prije odlaska na nalog
  const [filter, setFilter] = useState(spremljeno.filter || '')
  // Kvačica „samo": odabrani čip prikazuje SAMO naloge tog statusa (isti broj kao na čipu).
  // Zadano UKLJUČENO (#509, Veljko: „ne mogu pronaći naloge koji su gotovi ili zatvoreni" —
  // kumulativni prikaz je ispod „Gotovi"/„Zatvoreni" stavljao i sve otvorene naloge, pa se
  // gotovi gubili u popisu). Bez kvačice = kumulativno; izbor se pamti na uređaju.
  const [samo, setSamoS] = useState(() => {
    try { return localStorage.getItem('nalozi_samo') !== '0' } catch { return true }
  })
  const setSamo = (v) => {
    setSamoS(v)
    try { localStorage.setItem('nalozi_samo', v ? '1' : '0') } catch { /* bez spremanja */ }
  }
  const [q, setQ] = useState(spremljeno.q || '')
  useEffect(() => { pisiPopis({ filter, q }) }, [filter, q])
  // Kad se popis učita, vrati ga na mjesto gdje je bio (jednom, pa zaboravi položaj).
  const vracen = useRef(false)
  useEffect(() => {
    if (lista === null || vracen.current) return
    vracen.current = true
    if (spremljeno.poz) { vratiSkrol(spremljeno.poz); pisiPopis({ poz: null }) }
  }, [lista])
  const [greska, setGreska] = useState('')
  const [brisi, setBrisi] = useState(null) // nalog koji se potvrđuje za brisanje

  const jeVoditelj = korisnik.uloga === 'voditelj'
  const timerRef = useRef(null)
  const dugiRef = useRef(false)

  // Dohvati SVE naloge jednom; filtriranje i brojači idu na klijentu.
  const ucitaj = () => {
    setLista(null)
    api.nalozi('').then(setLista).catch((e) => setGreska(e.message))
  }
  useEffect(() => { ucitaj() }, [])
  // Tiho osvježavanje (bez spinnera) svakih 20 s i na povratak u aplikaciju.
  useAutoOsvjezi(() => api.nalozi('').then(setLista).catch(() => {}))

  // Broj naloga za pojedini čip (u_radu uključuje i „čeka dijelove").
  const brojZa = (k) => {
    if (!lista) return 0
    if (k === '') return lista.length
    if (k === 'sporo') return lista.filter((n) => n.sporo).length
    return lista.filter((n) => RAZINA[n.status] === RAZINA_FILTERA[k]).length
  }
  // Prolazi li nalog kroz odabrani status-filter (kumulativno ili „samo").
  const poStatusu = (n) => {
    if (!filter) return true
    if (filter === 'sporo') return !!n.sporo
    const sel = RAZINA_FILTERA[filter]
    const r = RAZINA[n.status]
    return samo ? r === sel : r <= sel
  }

  // Dugi pritisak (samo voditelj) → ponudi brisanje
  const start = (n) => {
    if (!jeVoditelj) return
    dugiRef.current = false
    timerRef.current = setTimeout(() => {
      dugiRef.current = true
      if (navigator.vibrate) navigator.vibrate(30)
      setBrisi(n)
    }, 500)
  }
  const kraj = () => clearTimeout(timerRef.current)
  const klik = (n) => {
    if (dugiRef.current) { dugiRef.current = false; return } // bio je dugi pritisak — ne otvaraj
    pisiPopis({ filter, q, poz: zapamtiSkrol() })
    nav(`/nalozi/${n.id}`)
  }

  const obrisi = async () => {
    try {
      await api.obrisiNalog(brisi.id)
      setBrisi(null)
      ucitaj()
    } catch (e) {
      setGreska(e.message)
      setBrisi(null)
    }
  }

  const naslov = korisnik.uloga === 'radnik' ? t('nalozi.title.radnik') : t('nalozi.title.ostalo')

  const nq = _norm(q.trim())
  // #920 (Veljko): upisan samo broj koji je GARAŽNI BROJ nekog vozila („314") → samo nalozi tog
  // vozila. Prije je „314" pogađao i broj naloga RN-2026-0314 (vozilo 347), pa se činilo da 314
  // ima nalog viška. Broj koji nije ničiji GB (npr. „0314") i dalje traži po svemu, i po broju naloga.
  const gbTrazi = /^\d+$/.test(nq) && lista && lista.some((n) => _norm(String(n.vozilo?.gb ?? '')) === nq)
    ? nq : null
  const prikazana = !lista ? null : lista.filter((n) =>
    poStatusu(n) && (!nq || (gbTrazi
      ? _norm(String(n.vozilo?.gb ?? '')) === gbTrazi
      : _norm(
        `${n.broj} ${n.naslov} ${n.vozilo?.gb || ''} ${n.vozilo?.registracija || ''} `
        + `${n.vozilo?.marka || ''} ${n.vozilo?.model || ''} ${n.voditelj?.ime || ''} ${n.vozac?.ime || ''}`
      ).includes(nq))))
  if (prikazana && filter === 'sporo') {
    prikazana.sort((a, b) => (tezinaSporo(b) - tezinaSporo(a)) || ((b.sporo.sati_bez_rada || 0) - (a.sporo.sati_bez_rada || 0)))
  }

  return (
    <Layout naslov={naslov}>
      <div className="polje-mik" style={{ marginBottom: 8 }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('nalozi.trazi')} />
        <MikrofonGumb naslov={t('nalozi.trazi')} onTekst={(tekst) => setQ(tekst)} />
      </div>
      <MobFilteri aktivno={filter !== FILTERI[0].k}
        sazetak={(() => {
          if (filter === 'sporo') return `${t('Spori.filter')}${lista ? ' ' + brojZa('sporo') : ''}`
          const f = FILTERI.find((x) => x.k === filter); return f ? `${t(f.lk)}${lista ? ' ' + brojZa(f.k) : ''}${samo ? '' : ' +'}` : ''
        })()}>
      <div className="chips-red">
        <div className="chips">
          {FILTERI.map((f) => (
            <span key={f.k} className={`chip ${filter === f.k ? 'akt' : ''}`} onClick={() => setFilter(f.k)}>
              {t(f.lk)}{lista ? <b className="chip-br"> {brojZa(f.k)}</b> : null}
            </span>
          ))}
          {lista && (brojZa('sporo') > 0 || filter === 'sporo') && (
            <span className={`chip ${filter === 'sporo' ? 'akt' : ''}`} title={t('Spori.hint')}
              onClick={() => setFilter(filter === 'sporo' ? '' : 'sporo')}
              style={filter === 'sporo' ? undefined : { color: BOJA_SPORO[lista.some((n) => n.sporo?.razina === 'alarm') ? 'alarm' : 'upozorenje'], fontWeight: 700 }}>
              {t('Spori.filter')}<b className="chip-br"> {brojZa('sporo')}</b>
            </span>
          )}
        </div>
        <label className="samo-tgl" title={t('filter.samoHint')}>
          <input type="checkbox" checked={samo} onChange={(e) => setSamo(e.target.checked)} />
          {t('filter.samo')}
        </label>
      </div>
      </MobFilteri>

      {greska && <div className="greska">{greska}</div>}
      {jeVoditelj && lista?.length > 0 && (
        <p className="meta" style={{ marginTop: 0 }}>{t('nalozi.savjetBrisi')}</p>
      )}
      {lista === null ? (
        <Spinner />
      ) : lista.length === 0 ? (
        <Prazno emo="🔧" tekst={t('nalozi.prazno')} />
      ) : prikazana.length === 0 ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>
          {q.trim() ? t('sif.nemaRezultata', { q: q.trim() }) : t('nalozi.prazno')}
        </p></div>
      ) : (
        <div className="nalozi-popis">{prikazana.map((n) => (
          <div
            key={n.id}
            className="karta klik"
            style={n.sporo ? { borderLeft: `4px solid ${BOJA_SPORO[n.sporo.razina]}` } : undefined}
            onClick={() => klik(n)}
            onTouchStart={() => start(n)}
            onTouchEnd={kraj}
            onTouchMove={kraj}
            onMouseDown={() => start(n)}
            onMouseUp={kraj}
            onMouseLeave={kraj}
            onContextMenu={(e) => { if (jeVoditelj) { e.preventDefault(); setBrisi(n) } }}
          >
            <div className="naslov-red">
              <div>
                <p className="meta" style={{ margin: 0 }}>{n.broj}</p>
                <h3>{n.naslov}</h3>
              </div>
              <Bedz vrsta={n.status} tekst={t('status.' + n.status)} />
            </div>
            <p className="meta">🚚 {voziloLabel(n.vozilo)}<ZadnjiVozac gb={n.vozilo?.gb} osim={n.vozac?.ime} />{n.valjci && <ValjciBedz kad={n.valjci} />}</p>
            {n.sporo && (
              <p className="meta" style={{ color: BOJA_SPORO[n.sporo.razina], fontWeight: 700 }} title={t('Spori.hint')}>
                {tekstSporo(t, n.sporo)}
              </p>
            )}
            {n.rok && <p className="meta">📅 {t('nalozi.rok')}: {datum(n.rok)}</p>}
            {(n.voditelj || n.vozac) && (
              <p className="meta">
                {n.voditelj && <>🧑‍🔧 {n.voditelj.ime}</>}
                {n.vozac && <> &nbsp; 🚛 {n.vozac.ime}</>}
              </p>
            )}
          </div>
        ))}</div>
      )}

      {/* Potvrda brisanja */}
      {brisi && (
        <div className="sheet-bg" onClick={() => setBrisi(null)}>
          <div className="sheet" onClick={(e) => e.stopPropagation()}>
            <h3 style={{ marginTop: 0 }}>{t('nalozi.obrisatiNalog')}</h3>
            <p className="meta">{brisi.broj} · {brisi.naslov}</p>
            <p className="meta" style={{ marginBottom: 16 }}>🚚 {voziloLabel(brisi.vozilo)} — {t('nalozi.brisanjeTrajno')}</p>
            <button className="btn opasno" onClick={obrisi}>{t('nalozi.obrisiNalog')}</button>
            <button className="btn sekund" onClick={() => setBrisi(null)} style={{ marginTop: 8 }}>{t('common.odustani')}</button>
          </div>
        </div>
      )}
    </Layout>
  )
}
