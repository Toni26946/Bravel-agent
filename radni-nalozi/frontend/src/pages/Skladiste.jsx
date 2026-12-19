import { Fragment, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { useAuth } from '../auth'
import { api, medijUrl } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import ZadnjiVozac from '../ZadnjiVozac'
import FazaDijela from '../FazaDijela'
import DijeloviPoVozilu from '../DijeloviPoVozilu'
import IzdatniceBezNaloga from '../IzdatniceBezNaloga'
import PonudeDijela from '../PonudeDijela'
import SkladistePrvo from '../SkladistePrvo'
import ProvjeraDijela from '../ProvjeraDijela'
import UpitDobavljacima from '../UpitDobavljacima'
import NacrtUpita from '../NacrtUpita'
import LokacijeArtikla, { useLokacije } from '../skladiste/LokacijeArtikla'
import { MobFilteri } from '../mobilno'

const praznaStavka = () => ({ artikl: '', kolicina: 1, jedinica: 'kom', cijena: '', rabat: '', za: [] })

// Raspored stavke: za koje vozilo (GB) / skladište i koliko — npr. 4 akumulatora: 2 za 174, 1 za P12, 1 skladište.
const brojKol = (v) => { const n = parseFloat(String(v ?? '').replace(',', '.')); return isNaN(n) ? 0 : n }
export const zaCisto = (za) => (za || [])
  .map((z) => ({ gb: z.skladiste ? null : ((z.gb || '').trim().toUpperCase() || null), skladiste: !!z.skladiste, kolicina: brojKol(z.kolicina),
    ...(z.narudzba_id ? { narudzba_id: z.narudzba_id } : {}) }))
  .filter((z) => (z.gb || z.skladiste) && z.kolicina > 0)
export const zaOpis = (za) => (za || []).map((z) => `${z.narudzba_id ? '🛒' : ''}${z.skladiste ? '📦' : z.gb} ×${String(z.kolicina).replace('.', ',')}`).join(' · ')

// GB za usporedbu: velika slova, bez razmaka i vodećih nula („0243" = „243").
const gbKljuc = (gb) => String(gb || '').toUpperCase().replace(/\s+/g, '').replace(/^0+(?=\d)/, '')
// Ima li stavka primke GB za koji postoji naručeni dio, a nije povezan (podsjetnik u tablici).
export const nepovezanaNarudzba = (s, narudzbe) => {
  const vezane = new Set((s.za || []).map((z) => z.narudzba_id).filter(Boolean))
  return (s.za || []).some((z) => !z.narudzba_id && !z.skladiste && z.gb
    && (narudzbe || []).some((n) => n.status !== 'stiglo' && !vezane.has(n.id) && gbKljuc(n.vozilo_gb) === gbKljuc(z.gb)))
}

// Narudžbe najsličnije nazivu artikla prve (riječi od 3+ slova u nazivu / kataloškom / napomeni).
const _rijeci = (s) => norm(s || '').split(/[^a-z0-9]+/).filter((w) => w.length >= 3)
const slicnost = (artikl, n) => {
  const tekst = norm(`${n.naziv || ''} ${n.kataloski || ''} ${n.napomena || ''}`)
  return _rijeci(artikl).filter((w) => tekst.includes(w)).length
}

export function RasporedVozila({ za, kolicina, onChange, narudzbe = [], artikl = '', jedinica = 'kom' }) {
  const { t } = useT()
  const [biram, setBiram] = useState(false)
  const ukupno = brojKol(kolicina)
  const rasporedjeno = (za || []).reduce((a, z) => a + brojKol(z.kolicina), 0)
  const ostatak = Math.max(0, Math.round((ukupno - rasporedjeno) * 1000) / 1000)
  // Red za vozilo je zadano 1 kom, ne sva količina (Toni 03.12.2026.).
  const prvi = Math.min(1, ukupno) || 1
  const postavi = (i, polje, v) => ((za || []).length
    ? onChange(za.map((z, j) => (j === i ? { ...z, [polje]: v } : z)))
    : onChange([{ gb: '', skladiste: false, kolicina: prvi, [polje]: v }]))
  // Novi red (Toni 03.12.2026. „mogu odabrati samo jedno vozilo"): prazan raspored ima
  // prikazni red 0 — on postaje pravi + doda se novi. Vozilo dobije 1 kom, skladište sav
  // ostatak; kad ostatka nema, novi red uzme 1 od reda s najviše komada.
  const dodaj = (skladiste) => {
    const redovi = (za || []).length ? za.map((z) => ({ ...z })) : [{ gb: '', skladiste: false, kolicina: prvi }]
    const zbroj = redovi.reduce((a, z) => a + brojKol(z.kolicina), 0)
    const ost = Math.max(0, Math.round((ukupno - zbroj) * 1000) / 1000)
    let nova = skladiste ? ost : Math.min(1, ost)
    if (nova <= 0) {
      let k = -1
      redovi.forEach((z, j) => {
        if (!z.narudzba_id && brojKol(z.kolicina) > 1 && (k < 0 || brojKol(z.kolicina) > brojKol(redovi[k].kolicina))) k = j
      })
      if (k >= 0) {
        redovi[k] = { ...redovi[k], kolicina: Math.round((brojKol(redovi[k].kolicina) - 1) * 1000) / 1000 }
        nova = 1
      }
    }
    onChange([...redovi, { gb: '', skladiste, kolicina: nova }])
  }
  // Dio stigao po narudžbi s kartice „Naručeni dijelovi" → GB i količina iz narudžbe.
  const nar = (id) => narudzbe.find((n) => n.id === id)
  const koristene = new Set((za || []).map((z) => z.narudzba_id).filter(Boolean))
  const slobodne = narudzbe.filter((n) => n.status !== 'stiglo' && !koristene.has(n.id))
    .map((n) => ({ n, s: slicnost(artikl, n) }))
    .sort((a, b) => b.s - a.s || (a.n.trazeno || '').localeCompare(b.n.trazeno || ''))
  const izNarudzbe = (n) => {
    onChange([...(za || []), { gb: n.vozilo_gb || '', skladiste: false, kolicina: Math.min(n.kolicina || 1, ostatak || n.kolicina || 1), narudzba_id: n.id }])
    setBiram(false)
  }
  // Prijedlog PO GB-u (Toni 03.12.2026.): upisan GB, a za to vozilo postoji naručeni dio →
  // „Poveži" (naziv s primke i s narudžbe ne moraju biti isti).
  const zaGb = (gb) => (gb ? slobodne.filter(({ n }) => gbKljuc(n.vozilo_gb) === gbKljuc(gb)) : [])
  const povezi = (i, n, prazan) => (prazan
    ? onChange([{ gb: n.vozilo_gb || '', skladiste: false, kolicina: ukupno || 1, narudzba_id: n.id }])
    : onChange(za.map((z, j) => (j === i ? { ...z, gb: n.vozilo_gb || z.gb, narudzba_id: n.id } : z))))
  // Sve po narudžbi (17.12.2026.): GB / skladište je preuzeto iz narudžbe — nema se što birati.
  const svePoNarudzbi = (za || []).length > 0 && za.every((z) => z.narudzba_id) && Math.abs(rasporedjeno - ukupno) < 1e-9
  const naSkladiste = (z) => { const n = nar(z.narudzba_id); return !!(z.skladiste || (n ? n.za_skladiste : !z.gb)) }
  return (
    <div className="raspored-vozila" title={t('Skladiste.zaGbTitle')}>
      <div className="rv-naslov">
        <span>{t('Skladiste.zaGb')}</span>
        {(za || []).length > 0 && (
          <span className={'rv-zbroj' + (Math.abs(rasporedjeno - ukupno) > 1e-9 ? ' rv-krivo' : '')}>
            {t('Skladiste.rasporedjeno', { r: String(rasporedjeno).replace('.', ','), u: String(ukupno).replace('.', ',') })}
          </span>
        )}
      </div>
      {/* Prazan raspored: polje za GB odmah spremno (Toni 02.12.2026. „ne možemo upisati GB") —
          prikazuje se kao red 0, pa upisivanje ne gubi fokus kad red postane pravi. */}
      {((za || []).length ? za : [{ gb: '', skladiste: false, kolicina: prvi, _prazan: true }]).map((z, i) => (
        <Fragment key={i}>
        <div className="rv-red">
          {z.narudzba_id
            ? <span className="rv-skl rv-nar" title={t('Skladiste.izNarudzbeTitle')}>
                🛒 {t('Skladiste.rvNaruceno')} → {naSkladiste(z) ? `📦 ${t('Skladiste.skladiste')}` : `🚚 GB ${z.gb}`}
                {nar(z.narudzba_id) ? <span className="meta"> · {nar(z.narudzba_id).naziv || nar(z.narudzba_id).kataloski || ''}{nar(z.narudzba_id).broj_naloga ? ` · ${nar(z.narudzba_id).broj_naloga}` : ''}</span> : null}
              </span>
            : z.skladiste
            ? <span className="rv-skl">📦 {t('Skladiste.skladiste')}</span>
            : <input value={z.gb || ''} placeholder="GB" maxLength={20} className="rv-gb"
                onChange={(e) => postavi(i, 'gb', e.target.value.toUpperCase())} />}
          <input type="text" inputMode="decimal" value={z.kolicina} className="rv-kol" aria-label={t('skl.kolicina')}
            onChange={(e) => postavi(i, 'kolicina', e.target.value.replace(/[^0-9.,]/g, ''))} />
          {/* Jedinica uz količinu — da se vidi da je to broj komada (Toni 03.12.2026. „kaj znači 500?") */}
          <span className="meta rv-jed">{String(jedinica || 'kom').toLowerCase()}</span>
          {!z._prazan && <button type="button" className="btn sekund mali" onClick={() => onChange((za || []).filter((_, j) => j !== i))} title={t('skl.makni')}>✕</button>}
        </div>
        {!z.narudzba_id && !z.skladiste && zaGb(z.gb).length > 0 && (
          <div className="rv-predlog">
            <span>{t('Skladiste.zaGbNaruceno', { gb: z.gb })}</span>
            {zaGb(z.gb).map(({ n }) => (
              <button key={n.id} type="button" className="btn mali" onClick={() => povezi(i, n, z._prazan)}>
                🛒 {n.naziv || n.kataloski || t('Skladiste.bezNaziva')} ×{String(n.kolicina).replace('.', ',')} · {t('Skladiste.povezi')}
              </button>
            ))}
          </div>
        )}
        </Fragment>
      ))}
      {!svePoNarudzbi && <div className="rv-gumbi">
        <button type="button" className="btn sekund mali" onClick={() => dodaj(false)}>{t('Skladiste.dodajVozilo')}</button>
        <button type="button" className="btn sekund mali" onClick={() => dodaj(true)}>{t('Skladiste.dodajSkladiste')}</button>
        {slobodne.length > 0 && (
          <button type="button" className={'btn mali' + (biram ? '' : ' sekund')} onClick={() => setBiram(!biram)}>
            {t('Skladiste.izNarudzbe', { n: slobodne.length })}
          </button>
        )}
      </div>}
      {biram && !svePoNarudzbi && (
        <div className="rv-narudzbe">
          {slobodne.map(({ n, s }) => (
            <button key={n.id} type="button" className={'rv-nar-opcija' + (s > 0 ? ' rv-nar-slicna' : '')} onClick={() => izNarudzbe(n)}>
              <b>GB {n.vozilo_gb || '—'}</b> · {n.naziv || n.kataloski || t('Skladiste.bezNaziva')}
              {n.kataloski && n.naziv ? <span className="meta"> · {n.kataloski}</span> : null}
              <span className="meta"> · {String(n.kolicina).replace('.', ',')} {n.jmj}{n.broj_naloga ? ` · ${n.broj_naloga}` : ''} · {t('Skladiste.st' + (n.status === 'naruceno' ? 'Naruceno' : 'Trazeno'))}</span>
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

// --- Narudžbe (dijelovi upisani iz naloga) — skladištar vidi i obrađuje ---
const NAR_ST = {
  trazeno: { t: 'Skladiste.stTrazeno', c: '#b45309', b: '#fff2db' },
  naruceno: { t: 'Skladiste.stNaruceno', c: '#1d4ed8', b: '#e5edff' },
  djelomicno: { t: 'Skladiste.stDjelomicno', c: '#7c3aed', b: '#efe7ff' },
  stiglo: { t: 'Skladiste.stStiglo', c: '#047857', b: '#dcfce7' },
  // Tok dijelova (15.12.2026.): dio je na stanju → čeka izdavanje sa skladišta → izdano
  za_izdati: { t: 'Faza.za_izdati', c: '#0e7490', b: '#e0f7fa' },
  izdano: { t: 'Faza.izdano', c: '#047857', b: '#dcfce7' },
}
// Tekst s jednim podebljanim dijelom: u prijevodu je mjesto označeno varijablom
// koja se zamjenjuje oznakom \u0001, a ovdje se na tom mjestu ubacuje <b>.
const sBold = (tekst, sadrzaj) => {
  const [a, b] = tekst.split('\u0001')
  return <>{a}<b>{sadrzaj}</b>{b ?? ''}</>
}
// dd.mm.gggg. iz ISO vremena
const dHR = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}.${d.getFullYear()}.`
}
const danaOd = (iso) => (iso ? Math.max(0, Math.floor((Date.now() - new Date(iso).getTime()) / 86400000)) : null)

// Gumb-filter (čip) za popise u skladištu.
function Cip({ akt, onClick, children }) {
  return <button className={'btn mali' + (akt ? '' : ' sekund')} onClick={onClick} style={{ whiteSpace: 'nowrap' }}>{children}</button>
}

// „+ Dio za naručiti" bez otvaranja naloga (Toni 03.12.2026.): GB → otvoreni nalog tog
// vozila; ili s kartice posla koji čeka dio (zadatak) → dio se veže na taj posao.
function NoviDioForma({ pocetno, onSpremljeno, onOdustani }) {
  const { t } = useT()
  const [f, setF] = useState({ gb: '', naziv: '', kataloski: '', kolicina: '1', jmj: 'kom', napomena: '', ...pocetno })
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)
  const ref = useRef(null)
  // Otvoreno s kartice niže na stranici → pomakni ekran na formu.
  useEffect(() => { if (ref.current) ref.current.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, [])
  const post = (k, v) => setF((x) => ({ ...x, [k]: v }))
  // Isti unos kao u nalogu (Toni 15.12.2026.): skladište prvo po kataloškom broju + slika skupog dijela.
  const [info, setInfo] = useState(null)
  const [provjeravam, setProvjeravam] = useState(false)
  const [fotke, setFotke] = useState([])
  const [slanjeSlike, setSlanjeSlike] = useState(false)
  const fileRef = useRef(null)
  const provjeraBr = useRef(0)
  const kolBroj = parseFloat(String(f.kolicina).replace(',', '.'))
  useEffect(() => {
    const kat = f.kataloski.trim(); const nz = f.naziv.trim()
    const br = ++provjeraBr.current
    if (kat.length < 3 && nz.length < 3) { setInfo(null); setProvjeravam(false); return undefined }
    setProvjeravam(true)
    const tm = setTimeout(() => {
      api.stanjeDijela({ kataloski: kat, naziv: nz, kolicina: kolBroj > 0 ? kolBroj : 1, gb: f.zadatak_id ? '' : f.gb.trim() })
        .then((r) => { if (br === provjeraBr.current) setInfo(r) })
        .catch(() => { if (br === provjeraBr.current) setInfo(null) })
        .finally(() => { if (br === provjeraBr.current) setProvjeravam(false) })
    }, 500)
    return () => clearTimeout(tm)
  }, [f.kataloski, f.naziv, f.kolicina, f.gb, f.zadatak_id])
  const dodajSliku = async (e) => {
    const files = Array.from(e.target.files || [])
    if (fileRef.current) fileRef.current.value = ''
    if (!files.length) return
    setSlanjeSlike(true)
    try {
      for (const fajl of files) {
        const fd = new FormData(); fd.append('slika', fajl)
        const r = await api.narudzbaFoto(fd)
        if (r && r.foto) setFotke((p) => [...p, r.foto])
      }
    } catch (err) { setGreska(err.message) }
    setSlanjeSlike(false)
  }
  // saSkl = koliko komada izdati sa skladišta (ima ga na stanju); ostatak ide na popis za narudžbu.
  const spremi = async (saSkl = 0) => {
    setGreska('')
    const kol = kolBroj
    if (!f.zadatak_id && !f.gb.trim()) return setGreska(t('Skladiste.ndUpisiGb'))
    if (!(f.naziv.trim() || f.kataloski.trim() || f.napomena.trim() || fotke.length)) return setGreska(t('Skladiste.ndUpisiDio'))
    if (!(kol > 0)) return setGreska(t('Skladiste.ndKolicina'))
    if (info && info.slika_obavezna && fotke.length === 0) return setGreska(t('Tok.dodajSliku'))
    setRadi(true)
    try {
      await api.novaNarudzba({ gb: f.zadatak_id ? null : f.gb.trim(), zadatak_id: f.zadatak_id || null, naziv: f.naziv.trim() || null,
        kataloski: f.kataloski.trim() || null, kolicina: kol, jmj: f.jmj.trim() || 'kom', napomena: f.napomena.trim() || null,
        fotografije: fotke, sifra: (info && info.sifra) || null, sa_skladista: saSkl > 0 ? Math.min(saSkl, kol) : null })
      onSpremljeno()
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }
  const mozeSaSkladista = info && info.sa_skladista > 0 && !provjeravam
  const brTxt = (x) => String(Math.round(x * 100) / 100).replace('.', ',')
  return (
    <div ref={ref} className="karta" style={{ marginBottom: 10, borderLeft: `4px solid ${NAR_ST.trazeno.c}` }}>
      <h3 style={{ margin: '0 0 6px' }}>{f.zadatak_id ? t('Skladiste.ndNaslovPosao', { gb: f.gb }) : t('Skladiste.ndNaslov')}</h3>
      {f.zadatak_opis && <p className="meta" style={{ marginTop: 0 }}>⏸ {f.zadatak_opis}</p>}
      {greska && <div className="greska">{greska}</div>}
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {!f.zadatak_id && (
          <div style={{ flex: '0 1 110px' }}>
            <label style={{ marginTop: 0 }}>GB</label>
            <input value={f.gb} onChange={(e) => post('gb', e.target.value)} placeholder="npr. 438" />
          </div>
        )}
        <div style={{ flex: '2 1 220px' }}>
          <label style={{ marginTop: 0 }}>{t('Skladiste.ndNaziv')}</label>
          <input value={f.naziv} onChange={(e) => post('naziv', e.target.value)} />
        </div>
        <div style={{ flex: '1 1 140px' }}>
          <label style={{ marginTop: 0 }}>{t('Skladiste.ndKataloski')}</label>
          <input value={f.kataloski} onChange={(e) => post('kataloski', e.target.value)} />
        </div>
        <div style={{ flex: '0 1 80px' }}>
          <label style={{ marginTop: 0 }}>{t('skl.kolicina')}</label>
          <input value={f.kolicina} inputMode="decimal" onChange={(e) => post('kolicina', e.target.value)} />
        </div>
        <div style={{ flex: '0 1 80px' }}>
          <label style={{ marginTop: 0 }}>{t('skl.jedinica')}</label>
          <input value={f.jmj} onChange={(e) => post('jmj', e.target.value)} />
        </div>
      </div>
      <label>{t('Skladiste.ndNapomena')}</label>
      <input value={f.napomena} onChange={(e) => post('napomena', e.target.value)} />
      {provjeravam && !info && <div className="meta" style={{ marginTop: 8 }}>{t('Tok.provjeravam')}</div>}
      {info && <ProvjeraDijela info={info} jmj={f.jmj.trim() || 'kom'} imaSliku={fotke.length > 0} kataloski={f.kataloski} />}
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
        <input ref={fileRef} type="file" accept="image/*" capture="environment" multiple onChange={dodajSliku} style={{ display: 'none' }} />
        <button className="btn sekund mali" type="button" disabled={slanjeSlike} onClick={() => fileRef.current && fileRef.current.click()}>{slanjeSlike ? t('common.ucitavam') : t('NalogDetalj.poslikajDio')}</button>
        {fotke.map((fo, i) => (
          <span key={i} style={{ position: 'relative', display: 'inline-block' }}>
            <img src={medijUrl(fo)} alt="" style={{ width: 44, height: 44, objectFit: 'cover', borderRadius: 6, border: '1px solid var(--line, #ddd)' }} />
            <span onClick={() => setFotke((p) => p.filter((_, j) => j !== i))} style={{ position: 'absolute', top: -6, right: -6, background: '#000', color: '#fff', borderRadius: 999, width: 18, height: 18, fontSize: 12, lineHeight: '18px', textAlign: 'center', cursor: 'pointer' }}>×</span>
          </span>
        ))}
      </div>
      <div className="btn-red" style={{ marginTop: 8 }}>
        {mozeSaSkladista ? (
          <>
            <button className="btn" style={{ flex: '2 1 240px' }} onClick={() => spremi(info.sa_skladista)} disabled={radi}>
              {radi ? '…' : info.naruciti > 0 ? t('Tok.btnIzdajNaruci', { a: brTxt(info.sa_skladista), b: brTxt(info.naruciti) }) : t('Tok.btnIzdaj', { n: brTxt(info.sa_skladista) })}
            </button>
            <button className="btn sekund" style={{ flex: '1 1 130px' }} onClick={() => spremi(0)} disabled={radi}>{t('Tok.btnIpakNaruci')}</button>
          </>
        ) : (
          <button className="btn" onClick={() => spremi(0)} disabled={radi}>{radi ? '…' : t('Skladiste.ndSpremi')}</button>
        )}
        {/* na mobitelu dugi gumb „Izdaj N sa skladišta + naruči M" ide u svoj red, da se tekst ne lomi u 4 retka */}
        <button className="btn sekund" style={mozeSaSkladista ? { flex: '1 1 130px' } : undefined} onClick={onOdustani} disabled={radi}>{t('common.odustani')}</button>
      </div>
    </div>
  )
}

// === Brza narudžba skladištara (Toni 07.12.2026.) ===
// Naručuje SKLADIŠTAR (telefon, mail, WhatsApp, web). Dobavljač + način + rok, pa dio(vi)
// za GB ili skladište. Ili slika / zalijepljen tekst poruke → AI složi stavke. Mehaničaru ništa.
export const NACINI = [
  { k: 'tel', ikona: '📞', t: 'Skladiste.nacinTel' },
  { k: 'mail', ikona: '✉️', t: 'Skladiste.nacinMail' },
  { k: 'wa', ikona: '💬', t: 'Skladiste.nacinWa' },
  { k: 'web', ikona: '🌐', t: 'Skladiste.nacinWeb' },
]
const isoZaDana = (n) => { const d = new Date(); d.setDate(d.getDate() + n); return d.toISOString().slice(0, 10) }
// posao = {zadatak_id, operacija_id, oznaka} ili {opis} (upisan) — dijelovi se predlažu ZA POSAO (Toni 07.12.2026.)
const praznaBrzaStavka = (gb = '', posao = null) => ({ gb, skladiste: false, posao, naziv: '', kataloski: '', sifra: null, kolicina: '1', jmj: 'kom', kljuc: Math.random() })
const kljucPosla = (s) => (s.skladiste ? 'skl' : s.posao ? (s.posao.zadatak_id ? 'z' + s.posao.zadatak_id : s.posao.operacija_id ? 'o' + s.posao.operacija_id : 'p' + s.gb.trim().toUpperCase() + '|' + s.posao.opis) : null)
const oznakaPosla = (o) => [o.kategorija, o.opis].filter(Boolean).join(' — ')

const kolTxt = (v) => String(v ?? '').replace('.', ',')
// Jedan redak u tražilici: naziv · kataloški · šifra · zadnji dobavljač · zadnja cijena
function opisArtikla(x, t) {
  const d = [x.naziv || x.kataloski, x.naziv && x.kataloski ? x.kataloski : null, x.sifra ? `#${x.sifra}` : null,
    x.dobavljac, x.cijena != null ? eur(x.cijena) : null, x.puta ? t('Skladiste.bnPuta', { n: x.puta }) : null]
  return d.filter(Boolean).join(' · ')
}

// Prijedlozi dijelova — za POSAO (povijest istog/sličnog posla, inače AI „prijedlog”) ili
// za skladište (30 najčešćih). Klik dodaje stavku.
const IZVOR_T = { gb: 'Skladiste.bnIzvorGb', model: 'Skladiste.bnIzvorModel', slicno: 'Skladiste.bnIzvorSlicno', ai: 'Skladiste.bnIzvorAi' }
function PrijedloziDijelova({ lista, naslov, skladiste, onUzmi }) {
  const { t } = useT()
  return (
    <div className={'bn-prijedlozi' + (skladiste ? ' bn-pr-skl' : '')}>
      <div className="meta bn-pr-naslov">{naslov}</div>
      <div className="bn-pr-lista">
        {lista.slice(0, skladiste ? 30 : 8).map((x, j) => (
          <button key={j} type="button" className={'bn-pr' + (x.izvor === 'gb' ? ' bn-pr-gb' : x.izvor === 'ai' ? ' bn-pr-ai' : '')}
            onClick={() => onUzmi(x)} title={opisArtikla(x, t)}>
            <span className="bn-pr-naziv">+ {x.naziv || x.kataloski}{IZVOR_T[x.izvor] && <span className="bn-pr-oznaka">{t(IZVOR_T[x.izvor])}</span>}</span>
            <span className="bn-pr-meta">
              {[x.sifra ? `#${x.sifra}` : x.kataloski, x.dobavljac, x.cijena != null ? eur(x.cijena) : null,
                `${kolTxt(x.kolicina)} ${x.jmj || 'kom'}`].filter(Boolean).join(' · ')}
            </span>
          </button>
        ))}
      </div>
    </div>
  )
}

function BrzaNarudzba({ pocetno, onSpremljeno, onOdustani }) {
  const { t } = useT()
  const [dob, setDob] = useState({ naziv: '', sifra: null })
  const [dobKljuc, setDobKljuc] = useState(0)
  const [nacin, setNacin] = useState('tel')
  const [rok, setRok] = useState(isoZaDana(2))
  const [stavke, setStavke] = useState([praznaBrzaStavka(pocetno?.gb || '', pocetno?.posao || null)])
  const [prijedlozi, setPrijedlozi] = useState({})   // {kljucPosla: [...] | null}
  const [operacije, setOperacije] = useState({})     // {GB: [otvoreni poslovi] | null}
  const [tekst, setTekst] = useState('')
  const [vidiAi, setVidiAi] = useState(false)
  const [slike, setSlike] = useState([])
  const [citam, setCitam] = useState(false)
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const ref = useRef(null)
  const fileRef = useRef(null)
  useEffect(() => { if (ref.current) ref.current.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, [])

  const postavi = (i, polje, v) => setStavke((s) => s.map((x, j) => (j === i ? { ...x, [polje]: v } : x)))
  const gbTimer = useRef(null)
  // GB upisan → otvoreni poslovi tog vozila; tek odabrani posao → dijelovi za njega.
  const gbTipka = (i, v) => {
    setStavke((s) => s.map((x, j) => (j === i ? { ...x, gb: v, posao: null } : x)))
    clearTimeout(gbTimer.current)
    if (v.trim()) gbTimer.current = setTimeout(() => ucitajOperacije(v), 450)
  }
  const ucitajOperacije = (gb) => {
    const k = (gb || '').trim().toUpperCase()
    if (!k || operacije[k] !== undefined) return
    setOperacije((p) => ({ ...p, [k]: null }))
    api.operacijeVozila(k).then((l) => setOperacije((p) => ({ ...p, [k]: Array.isArray(l) ? l : [] })))
      .catch(() => setOperacije((p) => ({ ...p, [k]: [] })))
  }
  const trazeno = useRef(new Set())
  const ucitajPrijedloge = (s) => {
    const k = kljucPosla(s)
    if (!k || prijedlozi[k] !== undefined || trazeno.current.has(k)) return
    trazeno.current.add(k)
    setPrijedlozi((p) => ({ ...p, [k]: null }))
    const par = s.skladiste ? {} : { gb: s.gb.trim(), zadatak_id: s.posao.zadatak_id, operacija_id: s.posao.operacija_id, opis: s.posao.opis }
    api.prijedloziNarudzbe(par).then((l) => setPrijedlozi((p) => ({ ...p, [k]: Array.isArray(l) ? l : [] })))
      .catch(() => setPrijedlozi((p) => ({ ...p, [k]: [] })))
  }
  useEffect(() => { stavke.forEach((s) => { if (!s.naziv) ucitajPrijedloge(s) }) }, [stavke])
  useEffect(() => { if (pocetno?.gb) ucitajOperacije(pocetno.gb) }, [])
  const odaberiPosao = (i, posao) => setStavke((s) => s.map((x, j) => (j === i ? { ...x, posao } : x)))
  const opisTimer = useRef(null)
  const [opisi, setOpisi] = useState({})   // upisan posao po retku (prije nego se pošalje)
  const upisiPosao = (i, v) => {
    setOpisi((o) => ({ ...o, [i]: v }))
    clearTimeout(opisTimer.current)
    opisTimer.current = setTimeout(() => odaberiPosao(i, v.trim().length >= 3 ? { opis: v.trim(), oznaka: v.trim() } : null), 700)
  }
  // Odabrani artikl (prijedlog ili tražilica) → popuni stavku: naziv, šifra, kataloški, jmj,
  // uobičajena količina; dobavljač iz povijesti ako još nije upisan.
  const popuniStavku = (st, x) => ({ ...st, naziv: x.naziv || '', kataloski: x.kataloski || '', sifra: x.sifra || null,
    jmj: (x.jmj || 'kom').toLowerCase(), kolicina: x.kolicina ? String(x.kolicina).replace('.', ',') : st.kolicina, v: (st.v || 0) + 1 })
  const predloziDobavljaca = (x) => {
    if (!dob.naziv && x.dobavljac) { setDob({ naziv: x.dobavljac, sifra: x.dobavljac_sifra || null }); setDobKljuc((k) => k + 1) }
  }
  // Jedan klik = stavka dodana; ispod se odmah otvara nova prazna (isti GB) za sljedeći prijedlog.
  const uzmiPrijedlog = (i, x) => {
    setStavke((s) => {
      const novo = s.map((st, j) => (j === i ? popuniStavku(st, x) : st))
      return i === s.length - 1 ? [...novo, { ...praznaBrzaStavka(s[i].gb, s[i].posao), skladiste: s[i].skladiste }] : novo
    })
    predloziDobavljaca(x)
  }

  const dodajSliku = async (e) => {
    const files = Array.from(e.target.files || []); e.target.value = ''
    for (const f of files) {
      const fd = new FormData(); fd.append('slika', f)
      try { const r = await api.narudzbaFoto(fd); setSlike((s) => [...s, r.foto]) } catch (err) { setGreska(err.message) }
    }
    setVidiAi(true)
  }
  const procitaj = async () => {
    if (!tekst.trim() && !slike.length) return setGreska(t('Skladiste.bnZalijepiIliSlika'))
    setGreska(''); setPoruka(''); setCitam(true)
    try {
      const r = await api.procitajNarudzbu({ tekst, fotke: slike })
      if (!r.ai) { setPoruka(t('skl.aiNedostupan')); return }
      if (r.dobavljac) { setDob({ naziv: r.dobavljac, sifra: r.dobavljac_sifra || null }); setDobKljuc((k) => k + 1) }
      if (r.rok) setRok(r.rok)
      if (r.stavke?.length) {
        setStavke(r.stavke.map((s) => ({ ...praznaBrzaStavka(s.gb || ''), naziv: s.naziv || '', kataloski: s.kataloski || '',
          kolicina: String(s.kolicina || 1).replace('.', ','), jmj: s.jmj || 'kom' })))
        setPoruka(t('Skladiste.bnProcitano', { n: r.stavke.length }))
      } else setPoruka(t('Skladiste.bnNistaProcitano'))
    } catch (err) { setGreska(err.message) } finally { setCitam(false) }
  }

  const spremi = async () => {
    setGreska('')
    const st = stavke.filter((s) => s.naziv.trim() || s.kataloski.trim() || s.sifra)
    if (!st.length) return setGreska(t('Skladiste.ndUpisiDio'))
    if (st.some((s) => !s.skladiste && !s.gb.trim())) return setGreska(t('Skladiste.bnGbIliSkladiste'))
    if (st.some((s) => !(brojKol(s.kolicina) > 0))) return setGreska(t('Skladiste.ndKolicina'))
    setRadi(true)
    try {
      await api.brzaNarudzba({ dobavljac: dob.naziv.trim() || null, dobavljac_sifra: dob.sifra, nacin, rok: rok || null,
        fotografije: slike, stavke: st.map((s) => ({ naziv: s.naziv.trim() || null, kataloski: s.kataloski.trim() || null, sifra: s.sifra,
          kolicina: brojKol(s.kolicina), jmj: s.jmj.trim() || 'kom', gb: s.skladiste ? null : s.gb.trim(), skladiste: s.skladiste,
          zadatak_id: (!s.skladiste && s.posao?.zadatak_id) || null })) })
      onSpremljeno(st.length)
    } catch (err) { setGreska(err.message) } finally { setRadi(false) }
  }

  return (
    <div ref={ref} className="karta brza-nar" style={{ marginBottom: 10, borderLeft: `4px solid ${NAR_ST.naruceno.c}` }}>
      <h3 style={{ margin: '0 0 8px' }}>{t('Skladiste.bnNaslov')}</h3>
      {greska && <div className="greska">{greska}</div>}
      {poruka && <div className="uspjeh" style={{ marginBottom: 6 }}>{poruka}</div>}

      {/* AI: slika ili zalijepljen tekst poruke/maila → stavke */}
      <div className="bn-ai">
        <button type="button" className="btn sekund mali" onClick={() => fileRef.current?.click()}>{t('Skladiste.bnSlika')}</button>
        <button type="button" className={'btn mali' + (vidiAi ? '' : ' sekund')} onClick={() => setVidiAi(!vidiAi)}>{t('Skladiste.bnZalijepi')}</button>
        <input ref={fileRef} type="file" accept="image/*" multiple hidden onChange={dodajSliku} />
      </div>
      {vidiAi && (
        <div style={{ marginTop: 6 }}>
          {slike.length > 0 && (
            <div style={{ display: 'flex', gap: 4, flexWrap: 'wrap', marginBottom: 6 }}>
              {slike.map((f, j) => (<img key={j} src={medijUrl(f)} alt="" style={{ width: 52, height: 52, objectFit: 'cover', borderRadius: 6, border: '1px solid var(--line,#ddd)' }} />))}
            </div>
          )}
          <textarea value={tekst} onChange={(e) => setTekst(e.target.value)} rows={4} placeholder={t('Skladiste.bnPhTekst')} style={{ width: '100%', boxSizing: 'border-box' }} />
          <button type="button" className="btn mali" onClick={procitaj} disabled={citam}>{citam ? t('Skladiste.bnCitam') : t('Skladiste.bnSlozi')}</button>
        </div>
      )}

      <div className="bn-zaglavlje">
        <div style={{ flex: '2 1 220px' }}>
          <label>{t('Skladiste.bnDobavljac')}</label>
          <Trazilica key={'bd' + dobKljuc} placeholder={t('Skladiste.phTraziDobavljaca')} pocetni={dob.naziv}
            trazi={(q) => api.arossPartneri(q)} opis={(p) => `${p.naziv}${p.mjesto ? ' · ' + p.mjesto : ''}`}
            onPick={(p) => setDob({ naziv: (p.naziv || '').trim(), sifra: p.sifra })}
            onTipka={(v) => setDob({ naziv: v, sifra: null })} />
        </div>
        <div style={{ flex: '1 1 150px' }}>
          <label>{t('Skladiste.bnRok')}</label>
          <input type="date" value={rok} onChange={(e) => setRok(e.target.value)} />
          <div className="bn-cipovi">
            <Cip akt={rok === isoZaDana(1)} onClick={() => setRok(isoZaDana(1))}>{t('Skladiste.bnSutra')}</Cip>
            <Cip akt={rok === isoZaDana(2)} onClick={() => setRok(isoZaDana(2))}>{t('Skladiste.bnZa2')}</Cip>
            <Cip akt={rok === isoZaDana(7)} onClick={() => setRok(isoZaDana(7))}>{t('Skladiste.bnZaTjedan')}</Cip>
          </div>
        </div>
      </div>
      <label>{t('Skladiste.bnNacin')}</label>
      <div className="bn-cipovi">
        {NACINI.map((n) => <Cip key={n.k} akt={nacin === n.k} onClick={() => setNacin(n.k)}>{n.ikona} {t(n.t)}</Cip>)}
      </div>

      <label style={{ marginTop: 10 }}>{t('Skladiste.bnDijelovi')}</label>
      {stavke.map((s, i) => {
        const kp = kljucPosla(s)
        const pr = kp ? prijedlozi[kp] : undefined
        const ops = !s.skladiste && s.gb.trim() ? operacije[s.gb.trim().toUpperCase()] : undefined
        return (
          <div key={s.kljuc} className="bn-stavka">
            <div className={'bn-red' + (s.skladiste ? ' bn-red-skl' : '')}>
              {s.skladiste
                ? <button type="button" className="btn sekund mali bn-skl" onClick={() => postavi(i, 'skladiste', false)} title={t('Skladiste.bnNaVozilo')}>📦 {t('Skladiste.skladiste')}</button>
                : <input className="bn-gb" value={s.gb} placeholder="GB" maxLength={20}
                    onChange={(e) => gbTipka(i, e.target.value.toUpperCase())} onBlur={() => ucitajOperacije(s.gb)} />}
              {!s.skladiste && <button type="button" className="btn sekund mali bn-skl-gumb" onClick={() => setStavke((st) => st.map((x, j) => (j === i ? { ...x, skladiste: true, gb: '', posao: null } : x)))} title={t('Skladiste.bnZaSkladiste')}>📦</button>}
              <div className="bn-dio">
                <Trazilica key={'a' + s.kljuc + '-' + (s.v || 0)} placeholder={t('Skladiste.bnPhDio')} pocetni={s.naziv}
                  trazi={(q) => api.artikliZaNarudzbu(q)}
                  opis={(x) => opisArtikla(x, t)}
                  oznaka={(x) => x.naziv || x.kataloski || ''}
                  onPick={(x) => { setStavke((st) => st.map((y, j) => (j === i ? popuniStavku(y, x) : y))); predloziDobavljaca(x) }}
                  onTipka={(v) => setStavke((st) => st.map((y, j) => (j === i ? { ...y, naziv: v, sifra: null } : y)))} />
              </div>
              <input className="bn-kol" value={s.kolicina} inputMode="decimal" onChange={(e) => postavi(i, 'kolicina', e.target.value.replace(/[^0-9.,]/g, ''))} aria-label={t('skl.kolicina')} />
              <span className="meta bn-jmj">{s.jmj}</span>
              {stavke.length > 1 && <button type="button" className="btn sekund mali bn-x" onClick={() => setStavke((st) => st.filter((_, j) => j !== i))}>✕</button>}
            </div>
            <input className="bn-kat" value={s.kataloski} placeholder={t('Skladiste.ndKataloski')} onChange={(e) => postavi(i, 'kataloski', e.target.value)} />
            {/* GB bez posla → odaberi posao (otvoreni zadaci vozila) ili ga upiši */}
            {!s.skladiste && s.gb.trim() && !s.posao && !s.naziv && (
              <div className="bn-poslovi">
                {ops === null && <div className="meta">{t('Skladiste.trazim')}</div>}
                {Array.isArray(ops) && ops.length > 0 && (<>
                  <div className="meta bn-pr-naslov">{t('Skladiste.bnZaKojiPosao')}</div>
                  <div className="bn-pr-lista">
                    {ops.map((o, j) => (
                      <button key={j} type="button" className="bn-posao" onClick={() => odaberiPosao(i, { zadatak_id: o.zadatak_id, operacija_id: o.operacija_id, oznaka: oznakaPosla(o) })}>
                        🔧 {oznakaPosla(o)} <span className="meta">· {o.nalog_broj}</span>
                      </button>
                    ))}
                  </div>
                </>)}
                {Array.isArray(ops) && ops.length === 0 && <div className="meta">{t('Skladiste.bnNemaPoslova', { gb: s.gb.trim() })}</div>}
                {Array.isArray(ops) && (
                  <input className="bn-upisi-posao" value={opisi[i] || ''} placeholder={t('Skladiste.bnUpisiPosao')} onChange={(e) => upisiPosao(i, e.target.value)} />
                )}
              </div>
            )}
            {!s.skladiste && s.posao && (
              <div className="bn-odabran-posao">
                <span>🔧 {s.posao.oznaka}</span>
                <button type="button" className="btn sekund mali" onClick={() => { odaberiPosao(i, null); setOpisi((o) => ({ ...o, [i]: '' })) }}>{t('Skladiste.bnPromijeniPosao')}</button>
              </div>
            )}
            {pr === null && !s.naziv && <div className="meta bn-pr-ucitavam">{s.skladiste ? t('Skladiste.trazim') : t('Skladiste.bnTrazimDijelove')}</div>}
            {Array.isArray(pr) && pr.length === 0 && !s.naziv && !s.skladiste && <div className="meta bn-pr-ucitavam">{t('Skladiste.bnNemaPrijedloga')}</div>}
            {Array.isArray(pr) && pr.length > 0 && !s.naziv && (
              <PrijedloziDijelova skladiste={s.skladiste} onUzmi={(x) => uzmiPrijedlog(i, x)}
                naslov={s.skladiste ? t('Skladiste.bnNajcesceSkl') : t('Skladiste.bnDijeloviZaPosao')}
                lista={pr.filter((x) => !stavke.some((y) => y !== s && y.naziv && (y.sifra ? y.sifra === x.sifra : y.naziv === x.naziv)
                  && kljucPosla(y) === kp))} />
            )}
          </div>
        )
      })}
      <button type="button" className="btn sekund mali" onClick={() => setStavke((s) => [...s, praznaBrzaStavka(s[s.length - 1]?.gb || '', s[s.length - 1]?.posao || null)])}>{t('Skladiste.bnJosDio')}</button>

      <div className="btn-red" style={{ marginTop: 10 }}>
        <button className="btn" onClick={spremi} disabled={radi}>{radi ? '…' : t('Skladiste.bnSpremi')}</button>
        <button className="btn sekund" onClick={onOdustani} disabled={radi}>{t('common.odustani')}</button>
      </div>
      <p className="meta" style={{ margin: '6px 0 0' }}>{t('Skladiste.bnNapomena')}</p>
    </div>
  )
}

// „Naručeno" na dijelu traženom iz naloga — kod koga, kako i do kada (rok → podsjetnik „kasni").
// „📦 Naruči za skladište" (Toni 17.12.2026.): dijelovi za policu, bez GB-a i bez naloga. Idu na
// popis „Za naručiti" s oznakom 📦 Skladište — ništa se ne naručuje samo.
function NaruciZaSkladiste({ onSpremljeno, onOdustani }) {
  const { t } = useT()
  const prazno = { naziv: '', kataloski: '', sifra: null, jmj: 'kom', kolicina: '1', dobavljac: null, dobavljac_sifra: null }
  const [stavke, setStavke] = useState([])
  const [unos, setUnos] = useState(prazno)
  const [kljuc, setKljuc] = useState(0)        // nova tražilica nakon svakog dodavanja
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const ref = useRef(null)
  useEffect(() => { if (ref.current) ref.current.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, [])
  const imaUnos = (u) => !!(u.naziv.trim() || u.kataloski.trim() || u.sifra)
  const dodaj = () => {
    setGreska('')
    if (!imaUnos(unos)) return setGreska(t('Skladiste.ndUpisiDio'))
    if (!(brojKol(unos.kolicina) > 0)) return setGreska(t('Skladiste.ndKolicina'))
    setStavke((s) => [...s, unos]); setUnos(prazno); setKljuc((k) => k + 1)
  }
  const spremi = async () => {
    setGreska('')
    const sve = imaUnos(unos) ? [...stavke, unos] : stavke      // i dio koji je još u polju
    if (!sve.length) return setGreska(t('Skladiste.ndUpisiDio'))
    if (sve.some((s) => !(brojKol(s.kolicina) > 0))) return setGreska(t('Skladiste.ndKolicina'))
    setRadi(true)
    try {
      await api.naruciZaSkladiste({ stavke: sve.map((s) => ({ naziv: s.naziv.trim() || null, kataloski: s.kataloski.trim() || null, sifra: s.sifra,
        kolicina: brojKol(s.kolicina), jmj: s.jmj || 'kom', dobavljac: s.dobavljac, dobavljac_sifra: s.dobavljac_sifra })) })
      onSpremljeno(sve.length)
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }
  const brojStavki = stavke.length + (imaUnos(unos) ? 1 : 0)
  // Prijedlog „zaliha je ispod uobičajene" (stanje u Aprossu < potrošnja zadnja 3 mjeseca; samo roba
  // za policu). Nikad ne blokira: „Ne sada" ga sakrije do sutra; „inače držimo" se ispravlja i pamti.
  const danasKljuc = new Date().toISOString().slice(0, 10)
  const [prij, setPrij] = useState(null)
  const [ozn, setOzn] = useState({})      // {sifra: false} = odznačeno
  const [kol, setKol] = useState({})      // ispravljena količina prijedloga
  const [drz, setDrz] = useState({})      // unos „inače držimo" (sprema se kad se izađe iz polja)
  const [skriveno, setSkriveno] = useState(() => { try { return localStorage.getItem('zs-ne-sada') === danasKljuc } catch { return false } })
  const ucitajPrij = () => api.zalihaPrijedlog().then((r) => setPrij(r.prijedlozi || [])).catch(() => setPrij([]))
  useEffect(() => { ucitajPrij() }, [])
  const bezKljuca = (o, k) => { const c = { ...o }; delete c[k]; return c }
  const spremiDrzimo = async (x) => {
    const v = (drz[x.sifra] ?? '').trim()
    if (v === '' || brojKol(v) === x.drzimo) return setDrz((d) => bezKljuca(d, x.sifra))
    setGreska('')
    try {
      await api.zalihaDrzimo({ sifra: x.sifra, drzimo: brojKol(v), naziv: x.naziv, kataloski: x.kataloski, jmj: x.jmj })
      setDrz((d) => bezKljuca(d, x.sifra)); setKol((k) => bezKljuca(k, x.sifra)); ucitajPrij()
    } catch (e) { setGreska(e.message) }
  }
  const oznaceni = (prij || []).filter((x) => ozn[x.sifra] !== false)
  const kolPrij = (x) => brojKol(kol[x.sifra] ?? x.prijedlog)
  const dodajOznacene = async () => {
    setGreska('')
    if (oznaceni.some((x) => !(kolPrij(x) > 0))) return setGreska(t('Skladiste.ndKolicina'))
    setRadi(true)
    try {
      await api.naruciZaSkladiste({ stavke: oznaceni.map((x) => ({ naziv: x.naziv, kataloski: x.kataloski, sifra: x.sifra, kolicina: kolPrij(x), jmj: x.jmj, dobavljac: x.dobavljac })) })
      onSpremljeno(oznaceni.length)
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }
  const neSada = () => { try { localStorage.setItem('zs-ne-sada', danasKljuc) } catch { /* privatni način */ } setSkriveno(true) }
  const vidiPrij = !skriveno && prij && prij.length > 0
  return (
    <div className="karta zs-forma" ref={ref}>
      <h3 style={{ margin: 0 }}>{t('Skladiste.btnZaSkladiste')}</h3>
      <p className="meta" style={{ margin: '4px 0 8px' }}>{t('Skladiste.zsOpis')}</p>
      {greska && <div className="greska">{greska}</div>}
      {vidiPrij && (
        <div className="zp-panel">
          <b>{t('Skladiste.zpNaslov')}</b>
          <p className="meta" style={{ margin: '2px 0 6px' }}>{t('Skladiste.zpOpis')}</p>
          {prij.map((x) => (
            <div key={x.sifra} className="zp-red">
              <label className="zp-art">
                <input type="checkbox" checked={ozn[x.sifra] !== false} onChange={(e) => setOzn((o) => ({ ...o, [x.sifra]: e.target.checked }))} />
                <span>
                  <strong>{x.naziv}</strong><span className="meta"> · #{x.sifra}</span>
                  <span className="meta zp-razlog">{x.potrosnja > 0
                    ? t('Skladiste.zpRazlog', { s: broj(x.stanje), j: x.jmj, k: broj(x.potrosnja), v: x.vozila })
                    : t('Skladiste.zpRazlogRucno', { s: broj(x.stanje), j: x.jmj })}{x.naruceno > 0 ? ' · ' + t('Skladiste.zpNaruceno', { n: broj(x.naruceno) }) : ''}</span>
                  <span className="meta zp-razlog">{x.dobavljac ? t('Skladiste.zpDobavljac', { d: x.dobavljac }) : t('Skladiste.zpDobNepoznat')}</span>
                </span>
              </label>
              <div className="zp-polja">
                <label className="zp-polje"><span className="meta">{t('Skladiste.zpDrzimo')}</span>
                  <input inputMode="decimal" value={drz[x.sifra] ?? String(x.drzimo).replace('.', ',')} onChange={(e) => setDrz((d) => ({ ...d, [x.sifra]: e.target.value }))} onBlur={() => spremiDrzimo(x)} /></label>
                <label className="zp-polje"><span className="meta">{t('Skladiste.zpPrijedlog')}</span>
                  <input inputMode="decimal" value={kol[x.sifra] ?? String(x.prijedlog).replace('.', ',')} onChange={(e) => setKol((k) => ({ ...k, [x.sifra]: e.target.value }))} /></label>
              </div>
            </div>
          ))}
          <div className="btn-red" style={{ marginTop: 8 }}>
            <button type="button" className="btn" disabled={radi || !oznaceni.length} onClick={dodajOznacene}>{t('Skladiste.zpDodaj', { n: oznaceni.length })}</button>
            <button type="button" className="btn sekund" onClick={neSada}>{t('Skladiste.zpNeSada')}</button>
          </div>
        </div>
      )}
      {vidiPrij && <b style={{ display: 'block', marginTop: 10 }}>{t('Skladiste.zsIliUpisi')}</b>}
      {stavke.map((s, i) => (
        <div key={i} className="zs-red">
          <span><strong>{broj(brojKol(s.kolicina))} {s.jmj}</strong> · {s.naziv || s.kataloski}{s.kataloski && s.naziv ? <span className="meta"> · {s.kataloski}</span> : ''}{s.sifra ? <span className="meta"> · #{s.sifra}</span> : ''}</span>
          <button type="button" className="btn sekund mali" onClick={() => setStavke((l) => l.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <div className="zs-unos">
        <div className="zs-dio">
          <Trazilica key={kljuc} umetnuto praznoTekst={(q) => t('Skladiste.zsNemaUSifrarniku', { q })} placeholder={t('Skladiste.zsDioPh')} pocetni="" trazi={(q) => api.artikliZaNarudzbu(q)}
            opis={(x) => `${x.naziv}${x.kataloski ? ' · ' + x.kataloski : ''}${x.sifra ? ' · #' + x.sifra : ''}`} oznaka={(x) => x.naziv || x.kataloski || ''}
            onPick={(x) => setUnos((u) => ({ ...u, naziv: x.naziv || '', kataloski: x.kataloski || '', sifra: x.sifra || null, jmj: (x.jmj || 'kom').toLowerCase(),
              dobavljac: x.dobavljac || null, dobavljac_sifra: x.dobavljac_sifra || null }))}
            onTipka={(v) => setUnos((u) => ({ ...prazno, kolicina: u.kolicina, naziv: v }))} />
        </div>
        <input className="zs-kol" inputMode="decimal" value={unos.kolicina} onChange={(e) => setUnos((u) => ({ ...u, kolicina: e.target.value }))} aria-label={t('Skladiste.zsKolicina')} />
        <span className="meta zs-jmj">{unos.jmj}</span>
        <button type="button" className="btn sekund" onClick={dodaj}>{t('Skladiste.zsDodaj')}</button>
      </div>
      <div className="btn-red" style={{ marginTop: 10 }}>
        <button type="button" className="btn" onClick={spremi} disabled={radi || !brojStavki}>{radi ? t('common.spremam') : t('Skladiste.zsSpremi', { n: brojStavki })}</button>
        <button type="button" className="btn sekund" onClick={onOdustani}>{t('common.odustani')}</button>
      </div>
    </div>
  )
}

function NarucenoForma({ n, onSpremljeno, onOdustani }) {
  const { t } = useT()
  const [dob, setDob] = useState({ naziv: n.dobavljac || '', sifra: n.dobavljac_sifra || null })
  const [nacin, setNacin] = useState(n.nacin || 'tel')
  const [rok, setRok] = useState(n.rok || isoZaDana(2))
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const spremi = async () => {
    setRadi(true); setGreska('')
    try { await api.narudzbaNaruceno(n.id, { dobavljac: dob.naziv.trim() || null, dobavljac_sifra: dob.sifra, nacin, rok: rok || null }); onSpremljeno() }
    catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }
  return (
    <div className="bn-mini">
      {greska && <div className="greska">{greska}</div>}
      <Trazilica placeholder={t('Skladiste.bnDobavljac')} pocetni={dob.naziv}
        trazi={(q) => api.arossPartneri(q)} opis={(p) => p.naziv}
        onPick={(p) => setDob({ naziv: (p.naziv || '').trim(), sifra: p.sifra })} onTipka={(v) => setDob({ naziv: v, sifra: null })} />
      <div className="bn-cipovi">{NACINI.map((x) => <Cip key={x.k} akt={nacin === x.k} onClick={() => setNacin(x.k)}>{x.ikona}</Cip>)}
        <input type="date" value={rok} onChange={(e) => setRok(e.target.value)} style={{ width: 'auto', margin: 0 }} /></div>
      <div style={{ display: 'flex', gap: 6, marginTop: 4 }}>
        <button className="btn mali" onClick={spremi} disabled={radi}>{t('Skladiste.btnNaruceno')}</button>
        <button className="btn sekund mali" onClick={onOdustani}>{t('common.odustani')}</button>
      </div>
    </div>
  )
}

// === Skladište → Nabava dijelova: praćenje statusa svakog dijela ===
// Dio upisan u nalogu (mehaničar/voditelj) → skladištar „Naručeno" → „Stiglo".
// Gore i dijelovi zbog kojih mehaničar čeka (stisnuo „Nemam dijelova").
export function SkladisteNarudzbe() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const smijeZaSkladiste = ['skladistar', 'voditelj'].includes(korisnik?.uloga)
  const [zaSkl, setZaSkl] = useState(false)          // obrazac „📦 Naruči za skladište"
  const [data, setData] = useState(null)
  const [vidiGotovo, setVidiGotovo] = useState(false)   // ugrađeni / u Aprossu (stupac Stiglo)
  const [q, setQ] = useState('')
  const [greska, setGreska] = useState('')
  const [dijelovi, setDijelovi] = useState([])       // zadaci koji čekaju dio (mehaničar)
  const [noviDio, setNoviDio] = useState(null)       // null | {} (po GB) | {zadatak_id, gb, …} (s posla)
  const [brza, setBrza] = useState(null)             // forma „⚡ Brza narudžba": null | {} | {gb, posao}
  const [narucujem, setNarucujem] = useState(null)   // id dijela za koji se upisuje dobavljač/rok
  const [filter, setFilter] = useState('ploca')      // ploca | naruceno | djelomicno | stiglo | kasni | skladiste
  const [poruka, setPoruka] = useState('')
  // Za naručiti PO DOBAVLJAČU (Toni 17.12.2026.): {dijelovi: {id: {dobavljac, izvor, cijena, upit_poslan}}, emailovi}
  const [dob, setDob] = useState(null)
  const [upitZa, setUpitZa] = useState(null)     // dobavljač čiji je nacrt upita otvoren
  const [biraDob, setBiraDob] = useState(null)   // id dijela kojem se bira dobavljač
  const ucitajDob = () => api.poDobavljacu().then(setDob).catch(() => {})
  const ucitaj = () => { ucitajDob(); return api.narudzbe().then(setData).catch((e) => setGreska(e.message)) }
  const ucitajDijelove = () => api.cekaDijelove().then((d) => setDijelovi(Array.isArray(d) ? d : [])).catch(() => {})
  // Ponude za dijelove „za naručiti" (dobavljači + web trgovine): {narudzba_id: {ponude, najjeftinija_id}}
  const [ponude, setPonude] = useState({})
  const [upitOtv, setUpitOtv] = useState(false)
  const ucitajPonude = () => api.ponude().then((d) => setPonude(d || {})).catch(() => {})
  useEffect(() => { ucitaj(); ucitajDijelove(); ucitajPonude() }, [])
  const postavi = async (id, status) => {
    setGreska('')
    try { await api.narudzbaStatus(id, status); ucitaj() } catch (e) { setGreska(e.message) }
  }
  const dioStigao = async (zid) => {
    setGreska('')
    try { await api.dioStigao(zid); setDijelovi((p) => p.filter((o) => o.zadatak_id !== zid)); ucitaj() } catch (e) { setGreska(e.message) }
  }
  // Tok dijelova: dio je na stanju → skladištar jednim klikom potvrdi izdavanje (izdatnica na nalogu).
  const [izdajem, setIzdajem] = useState(null)
  const izdaj = async (n) => {
    setGreska(''); setPoruka(''); setIzdajem(n.id)
    try {
      await api.izdajNarudzbu(n.id)
      setPoruka(t('Tok.izdanoPoruka', { n: `${broj(n.kolicina)} ${n.jmj} ${n.naziv || n.kataloski || ''}`.trim(), gb: n.vozilo_gb || '—' }))
      ucitaj()
    } catch (e) { setGreska(e.message) } finally { setIzdajem(null) }
  }

  // Tri stupca (Toni 03.12.2026.): za naručiti · naručeno · stiglo. Najstariji traženi gore;
  // u „Stiglo" gore dijelovi koji još nisu ugrađeni, ugrađeni/u Aprossu skupljeni dolje.
  const qn = norm(q.trim())
  const svi = (data || [])
    .filter((n) => !qn || norm([n.vozilo_gb, n.naziv, n.kataloski, n.broj_naloga, n.napomena, n.trazio, n.sasija, n.vozilo_naziv].join(' ')).includes(qn))
  const poTrazenju = (a, b) => (a.trazeno || '').localeCompare(b.trazeno || '')
  const zaNaruciti = svi.filter((n) => n.status === 'trazeno').sort(poTrazenju)
  // Naručeno + djelomično stiglo; zakašnjeli (prošao rok) gore.
  const naruceno = svi.filter((n) => n.status === 'naruceno' || n.status === 'djelomicno')
    .sort((a, b) => (b.kasni_dana || 0) - (a.kasni_dana || 0) || (a.naruceno || a.trazeno || '').localeCompare(b.naruceno || b.trazeno || ''))
  const kasni = naruceno.filter((n) => n.kasni_dana)
  const FILTRI = {
    naruceno: (n) => n.status === 'naruceno',
    djelomicno: (n) => n.status === 'djelomicno',
    stiglo: (n) => n.status === 'stiglo',
    kasni: (n) => !!n.kasni_dana,
    skladiste: (n) => n.za_skladiste,
    za_izdati: (n) => trebaIzdati(n),
  }
  const gotovo = (n) => n.faza === 'ugradjeno' || n.faza === 'apross'
  // „Nalog za izdavanje": dio koji je na stanju (za_izdati) ILI je naručen pa stigao primkom za
  // vozilo naloga i još nije izdan — oba se potvrđuju istim klikom „✓ Izdano".
  const stigaoZaVozilo = (n) => n.status === 'stiglo' && !!n.nalog_id && n.primka_id != null && !gotovo(n)
  const trebaIzdati = (n) => n.status === 'za_izdati' || stigaoZaVozilo(n)
  const zaIzdati = svi.filter(trebaIzdati).sort(poTrazenju)
  const izdano = svi.filter((n) => n.status === 'izdano').sort((a, b) => (b.ugradjeno_kad || '').localeCompare(a.ugradjeno_kad || ''))
  const stiglo = svi.filter((n) => n.status === 'stiglo').sort((a, b) => (b.stiglo || '').localeCompare(a.stiglo || ''))
  const stigloCeka = stiglo.filter((n) => !gotovo(n) && !stigaoZaVozilo(n))
  const stigloGotovo = stiglo.filter(gotovo)

  // Grupe „Za naručiti" po dobavljaču: najviše dijelova gore, „dobavljač nije poznat" na dnu.
  const dd = (n) => (dob && dob.dijelovi && dob.dijelovi[n.id]) || {}
  const dobK = (s) => norm(s || '').replace(/[^a-z0-9]+/g, '')
  const ddmm = (iso) => { const x = new Date(iso); return `${String(x.getDate()).padStart(2, '0')}.${String(x.getMonth() + 1).padStart(2, '0')}.` }
  const grupe = []
  zaNaruciti.forEach((n) => {
    const naziv = dd(n).dobavljac || ''
    let g = grupe.find((x) => dobK(x.naziv) === dobK(naziv))
    if (!g) { g = { naziv, dijelovi: [] }; grupe.push(g) }
    g.dijelovi.push(n)
  })
  grupe.sort((a, b) => (!a.naziv) - (!b.naziv) || b.dijelovi.length - a.dijelovi.length || a.naziv.localeCompare(b.naziv))
  const odaberiDob = async (n, p) => {
    setGreska('')
    try { await api.dobavljacDijela(n.id, p ? { dobavljac: (p.naziv || '').trim(), dobavljac_sifra: p.sifra ?? null } : { dobavljac: '' }); setBiraDob(null); ucitajDob() }
    catch (e) { setGreska(e.message) }
  }
  const makniUpit = async (n) => { try { await api.upitPoslan({ ids: [n.id], poslan: false }); ucitajDob() } catch (e) { setGreska(e.message) } }
  const dobRed = (n) => {
    const d = dd(n)
    return (
      <div className="dob-red">
        <span className="meta">
          {d.dobavljac ? <>{t(d.izvor === 'povijest' ? 'Pon.dobZadnjiPut' : 'Pon.dobOdabran', { d: d.dobavljac })}{d.cijena != null ? ` · ${eur(d.cijena)}` : ''}</> : t('Pon.dobNemaUPovijesti')}
        </span>
        {d.upit_poslan && <button type="button" className="dob-upit" title={t('Pon.upitPoslanMakni')} onClick={() => makniUpit(n)}>✉️ {t('Pon.upitPoslan', { d: ddmm(d.upit_poslan) })}</button>}
        <button type="button" className="dob-link" onClick={() => setBiraDob(biraDob === n.id ? null : n.id)}>{t(d.dobavljac ? 'Pon.dobPromijeni' : 'Pon.dobOdaberi')}</button>
        {biraDob === n.id && (
          <div className="dob-biraj">
            {/* gumbi IZNAD tražilice — padajući popis se otvara prema dolje i ne smije ih prekriti */}
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {d.izvor === 'odabran' && <button type="button" className="btn sekund mali" onClick={() => odaberiDob(n, null)}>{t('Pon.dobVratiPrijedlog')}</button>}
              <button type="button" className="btn sekund mali" onClick={() => setBiraDob(null)}>{t('common.odustani')}</button>
            </div>
            <Trazilica placeholder={t('Skladiste.bnDobavljac')} pocetni="" trazi={(q) => api.arossPartneri(q)} opis={(p) => p.naziv} onPick={(p) => odaberiDob(n, p)}
              onKreiraj={async (q) => { await odaberiDob(n, { naziv: q, sifra: null }); return null }} kreirajTekst={(q) => t('Pon.dobUpisiRucno', { q })} />
          </div>
        )}
      </div>
    )
  }

  const kartica = (n) => {
    const st = NAR_ST[n.status] || NAR_ST.trazeno
    const dana = (n.status === 'trazeno' || n.status === 'za_izdati') ? danaOd(n.trazeno) : n.status === 'naruceno' ? danaOd(n.naruceno || n.trazeno) : null
    const skl = n.status === 'za_izdati' || n.status === 'izdano'   // ide sa skladišta, ne naručuje se
    return (
      <div key={n.id} className="karta" style={{ borderLeft: `4px solid ${n.kasni_dana ? 'var(--crveno, #c00)' : st.c}` }}>
        <div>{n.za_skladiste
          ? <strong>📦 {t('Skladiste.skladiste')}</strong>
          : <><strong>🚚 GB {n.vozilo_gb || '—'}</strong><ZadnjiVozac gb={n.vozilo_gb} /></>}
          {n.broj_naloga ? <span className="meta"> · {n.broj_naloga}</span> : ''}</div>
        {!n.za_skladiste && (n.sasija || n.vozilo_naziv) && (
          <div className="meta" style={{ marginTop: 1 }}>
            {n.vozilo_naziv || ''}{n.vozilo_naziv && n.sasija ? ' · ' : ''}
            {n.sasija ? <>{t('Tok.sasija')}: <b style={{ userSelect: 'all', letterSpacing: '.02em' }}>{n.sasija}</b></> : null}
          </div>
        )}
        <div style={{ marginTop: 2 }}>
          <strong>{broj(n.kolicina)} {n.jmj}</strong> · {n.naziv || t('Skladiste.bezNaziva')}
          {n.kataloski ? <> · <b style={{ userSelect: 'all' }}>{n.kataloski}</b></> : ''}
        </div>
        {skl && <div className="bn-znacka" style={{ color: st.c, background: st.b }}>{t(st.t)}</div>}
        {stigaoZaVozilo(n) && <div className="bn-znacka" style={{ color: NAR_ST.za_izdati.c, background: NAR_ST.za_izdati.b }}>{t('Tok.stigloCeka')}</div>}
        {n.status === 'djelomicno' && (
          <div className="bn-znacka" style={{ color: NAR_ST.djelomicno.c, background: NAR_ST.djelomicno.b }}>
            {t('Skladiste.djelomicnoStiglo', { s: broj(n.kolicina_stiglo || 0), u: broj(n.kolicina) })}
          </div>
        )}
        {(n.dobavljac || n.rok) && (
          <div className="meta" style={{ marginTop: 2 }}>
            {n.nacin ? (NACINI.find((x) => x.k === n.nacin)?.ikona || '') + ' ' : ''}{n.dobavljac || ''}
            {n.rok ? <> · {t('Skladiste.rokDo', { datum: dHR(n.rok) })}</> : null}
          </div>
        )}
        {n.kasni_dana ? (
          <div style={{ fontWeight: 800, color: 'var(--crveno, #c00)', marginTop: 2 }}>
            ⚠ {n.kasni_dana === 1 ? t('Skladiste.kasniDan') : t('Skladiste.kasniDana', { n: n.kasni_dana })}
          </div>
        ) : null}
        {n.napomena ? <div className="meta">{n.napomena}</div> : null}
        {n.zadatak_ceka && n.zadatak_opis && (
          <div className="meta" style={{ marginTop: 2, fontWeight: 700, color: NAR_ST.trazeno.c }}>{t('Skladiste.posaoCekaOvaj', { opis: n.zadatak_opis })}</div>
        )}
        <div className="meta" style={{ marginTop: 4 }}>
          {t('Skladiste.trazenoDatum', { datum: dHR(n.trazeno) })}{n.trazio ? ` (${n.trazio})` : ''}
          {n.naruceno ? t('Skladiste.narucenoStrelica', { datum: dHR(n.naruceno) }) : ''}
          {n.stiglo ? t('Skladiste.stiglo', { datum: dHR(n.stiglo) }) : ''}
          {n.primka_id ? <Link to="/skladiste/primke" className="meta"> · 📥 {t('Skladiste.poPrimki')}</Link> : ''}
        </div>
        {dana != null && (
          <div className="meta" style={{ fontWeight: 700, color: dana >= 5 ? 'var(--crveno, #c00)' : undefined }}>
            {dana === 1 ? t('Skladiste.cekaDan', { n: dana }) : t('Skladiste.cekaDana', { n: dana })}
          </div>
        )}
        {(n.fotografije || []).length > 0 && (
          <div style={{ display: 'flex', gap: 4, marginTop: 4, flexWrap: 'wrap' }}>
            {n.fotografije.map((f, j) => (<a key={j} href={medijUrl(f)} target="_blank" rel="noreferrer"><img src={medijUrl(f)} alt="" style={{ width: 44, height: 44, objectFit: 'cover', borderRadius: 4, border: '1px solid var(--line,#ddd)' }} /></a>))}
          </div>
        )}
        {(n.status === 'stiglo' || n.status === 'izdano') && <FazaDijela n={n} />}
        {narucujem === n.id && <NarucenoForma n={n} onOdustani={() => setNarucujem(null)} onSpremljeno={() => { setNarucujem(null); ucitaj() }} />}
        {n.status === 'trazeno' && n.nalog_id && !n.za_skladiste && narucujem !== n.id && (
          <SkladistePrvo n={n} naGresku={setGreska} onGotovo={(kol) => { setPoruka(t('Tok.upisanoIzdati', { n: `${broj(kol)} ${n.jmj}` })); ucitaj(); ucitajPonude() }} />
        )}
        {n.status === 'trazeno' && dob && dobRed(n)}
        {n.status === 'trazeno' && (
          <PonudeDijela n={n} podaci={ponude[n.id]} naGresku={setGreska}
            onPromjena={(id, r) => setPonude((p) => ({ ...p, [id]: r }))}
            onNaruceno={(dio, p) => { setPoruka(t('Pon.narucenoKod', { n: `${broj(dio.kolicina)} ${dio.jmj} ${dio.naziv || dio.kataloski || ''}`.trim(), d: p.dobavljac })); ucitaj(); ucitajPonude() }} />
        )}
        <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
          {trebaIzdati(n) && <button className="btn mali" disabled={izdajem === n.id} onClick={() => izdaj(n)}>{izdajem === n.id ? '…' : t('Tok.btnIzdano')}</button>}
          {n.status === 'za_izdati' && <button className="btn sekund mali" disabled={izdajem === n.id} onClick={() => postavi(n.id, 'trazeno')}>{t('Tok.btnNemaNaPolici')}</button>}
          {n.status === 'trazeno' && narucujem !== n.id && <button className="btn mali" onClick={() => setNarucujem(n.id)}>{t('Skladiste.btnNaruceno')}</button>}
          {n.status === 'naruceno' && narucujem !== n.id && <button className="btn sekund mali" onClick={() => setNarucujem(n.id)}>{n.rok ? t('Skladiste.btnRok') : t('Skladiste.btnDodajRok')}</button>}
          {!skl && n.status !== 'stiglo' && <button className="btn mali" onClick={() => postavi(n.id, 'stiglo')}>{t('Skladiste.btnStiglo')}</button>}
          {n.status === 'stiglo' && n.zadatak_ceka && <button className="btn mali" title={t('Skladiste.dioStigaoTitle')} onClick={() => dioStigao(n.zadatak_id)}>{t('Skladiste.btnVratiPosao')}</button>}
          {!skl && n.status !== 'trazeno' && !gotovo(n) && <button className="btn sekund mali" onClick={() => postavi(n.id, 'trazeno')}>{t('Skladiste.btnVrati')}</button>}
        </div>
      </div>
    )
  }
  const prazno = <p className="meta" style={{ margin: '6px 2px' }}>{t('Skladiste.kolPrazno')}</p>

  // Operacije na nalozima koje stoje jer fali dio — kartice u stupcu „Za naručiti"
  // (Toni 03.12.2026.: bez zasebnog bloka). „Dio stigao" vraća operaciju u rad.
  // Posao za koji je dio već upisan ne prikazuje se zasebno — prati ga kartica tog dijela.
  const vezaniPoslovi = new Set((data || []).filter((n) => n.zadatak_id).map((n) => n.zadatak_id))
  const cekaju = dijelovi
    .filter((o) => !vezaniPoslovi.has(o.zadatak_id))
    .map((o) => ({ ...o, opisCist: (o.opis || '').replace(/\s*\[naručen dio:[^\]]*\]\s*/gi, ' ').trim(),
      dioCist: o.dio && !/^nemam dijelova$/i.test(o.dio.trim()) ? o.dio.trim() : '' }))
    .filter((o) => !qn || norm([o.gb, o.vozilo, o.kategorija, o.opisCist, o.dioCist].join(' ')).includes(qn))
  const karticaCeka = (o) => (
    <div key={'z' + o.zadatak_id} className="karta" style={{ borderLeft: `4px dashed ${NAR_ST.trazeno.c}` }}>
      <div className="meta" style={{ fontWeight: 700, color: NAR_ST.trazeno.c }}>{t('Skladiste.cekaOperacija')}</div>
      <div><strong>🚚 GB {o.gb || '—'}</strong><ZadnjiVozac gb={o.gb} />{o.vozilo ? <span className="meta"> · {o.vozilo}</span> : ''}</div>
      <div style={{ marginTop: 2 }}>{o.kategorija ? <strong>{o.kategorija} — </strong> : ''}{o.opisCist}</div>
      {o.dioCist && <div style={{ marginTop: 2 }}>{t('Skladiste.trebaDio', { dio: o.dioCist })}</div>}
      {Array.isArray(o.fotografije) && o.fotografije.length > 0 && (
        <div style={{ display: 'flex', gap: 4, marginTop: 4, flexWrap: 'wrap' }}>
          {o.fotografije.map((f, j) => (<a key={j} href={medijUrl(f)} target="_blank" rel="noreferrer"><img src={medijUrl(f)} alt="" style={{ width: 44, height: 44, objectFit: 'cover', borderRadius: 4, border: '1px solid var(--line,#ddd)' }} /></a>))}
        </div>
      )}
      <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
        <button className="btn mali" onClick={() => { setNoviDio(null); setPoruka(''); setBrza({ gb: o.gb || '', posao: { zadatak_id: o.zadatak_id,
          oznaka: (o.kategorija ? o.kategorija + ' — ' : '') + o.opisCist } }) }}>{t('Skladiste.btnNaruciZaOvo')}</button>
        <button className="btn sekund mali" onClick={() => setNoviDio({ zadatak_id: o.zadatak_id, gb: o.gb || '', naziv: o.dioCist,
          zadatak_opis: (o.kategorija ? o.kategorija + ' — ' : '') + o.opisCist })}>{t('Skladiste.btnUpisiDio')}</button>
        <button className="btn sekund mali" title={t('Skladiste.dioStigaoTitle')} onClick={() => dioStigao(o.zadatak_id)}>{t('Skladiste.btnDioStigao')}</button>
      </div>
    </div>
  )

  return (
    <Layout naslov={t('skl.narudzbeTab')} siroko>
      {greska && <div className="greska">{greska}</div>}

      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('Skladiste.narudzbeOpis')}</p>
      {poruka && <div className="uspjeh">{poruka}</div>}
      <div className="bn-alati">
        {!brza && <button className="btn" onClick={() => { setBrza({}); setNoviDio(null); setPoruka('') }}>{t('Skladiste.btnBrzaNarudzba')}</button>}
        {!noviDio && !brza && <button className="btn sekund" onClick={() => setNoviDio({})}>{t('Skladiste.btnNoviDio')}</button>}
        {smijeZaSkladiste && !zaSkl && <button className="btn sekund" onClick={() => { setZaSkl(true); setPoruka('') }}>{t('Skladiste.btnZaSkladiste')}</button>}
        {!upitOtv && <button className="btn sekund" onClick={() => setUpitOtv(true)}>{t('Pon.btnUpit')}</button>}
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Skladiste.phTraziNarudzbe')} />
      </div>
      {upitOtv && <UpitDobavljacima key={(data || []).filter((n) => n.status === 'trazeno').length} onZatvori={() => setUpitOtv(false)} onSpremljeno={ucitajPonude} />}
      {zaSkl && (
        <NaruciZaSkladiste onOdustani={() => setZaSkl(false)}
          onSpremljeno={(n) => { setZaSkl(false); setPoruka(t('Skladiste.zsSpremljeno', { n })); ucitaj() }} />
      )}
      {brza && (
        <BrzaNarudzba key={brza.posao?.zadatak_id || 'nova'} pocetno={brza} onOdustani={() => setBrza(null)}
          onSpremljeno={(n) => { setBrza(null); setPoruka(t('Skladiste.bnSpremljeno', { n })); ucitaj(); ucitajDijelove() }} />
      )}
      {noviDio && (
        <NoviDioForma key={noviDio.zadatak_id || 'gb'} pocetno={noviDio} onOdustani={() => setNoviDio(null)}
          onSpremljeno={() => { setNoviDio(null); ucitaj(); ucitajDijelove() }} />
      )}
      {data !== null && (
        <MobFilteri aktivno={filter !== 'ploca'} sazetak={{
          ploca: t('Skladiste.fPloca'), naruceno: t('Skladiste.stNaruceno'), djelomicno: t('Skladiste.stDjelomicno'),
          stiglo: t('Skladiste.stStiglo'), kasni: t('Skladiste.fKasni'), skladiste: t('Skladiste.skladiste'),
          za_izdati: t('Tok.fZaIzdati'),
        }[filter] || ''}>
        <div className="bn-filtri">
          <Cip akt={filter === 'ploca'} onClick={() => setFilter('ploca')}>{t('Skladiste.fPloca')}</Cip>
          {zaIzdati.length > 0 && <Cip akt={filter === 'za_izdati'} onClick={() => setFilter('za_izdati')}>{t('Tok.fZaIzdati')} ({zaIzdati.length})</Cip>}
          <Cip akt={filter === 'naruceno'} onClick={() => setFilter('naruceno')}>{t('Skladiste.stNaruceno')} ({svi.filter(FILTRI.naruceno).length})</Cip>
          <Cip akt={filter === 'djelomicno'} onClick={() => setFilter('djelomicno')}>◐ {t('Skladiste.stDjelomicno')} ({svi.filter(FILTRI.djelomicno).length})</Cip>
          <Cip akt={filter === 'stiglo'} onClick={() => setFilter('stiglo')}>{t('Skladiste.stStiglo')} ({stiglo.length})</Cip>
          <Cip akt={filter === 'kasni'} onClick={() => setFilter('kasni')}>⚠ {t('Skladiste.fKasni')} ({kasni.length})</Cip>
          <Cip akt={filter === 'skladiste'} onClick={() => setFilter('skladiste')}>📦 {t('Skladiste.skladiste')} ({svi.filter(FILTRI.skladiste).length})</Cip>
        </div>
        </MobFilteri>
      )}

      {data === null ? <Spinner /> : filter !== 'ploca' ? (
        <div className="bn-popis">
          {(() => {
            const l = svi.filter(FILTRI[filter]).sort((a, b) => (b.kasni_dana || 0) - (a.kasni_dana || 0) || (b.naruceno || b.trazeno || '').localeCompare(a.naruceno || a.trazeno || ''))
            return l.length ? l.map(kartica) : prazno
          })()}
        </div>
      ) : (
        <>
        {zaIzdati.length > 0 && (
          <section className="nabava-stupac tok-za-izdati" style={{ borderTop: `4px solid ${NAR_ST.za_izdati.c}`, marginBottom: 12 }}>
            <h3>{t('Tok.zaIzdatiNaslov', { n: zaIzdati.length })}</h3>
            <p className="meta" style={{ margin: '0 2px 6px' }}>{t('Tok.zaIzdatiOpis')}</p>
            <div className="bn-popis">{zaIzdati.map(kartica)}</div>
          </section>
        )}
        <div className="nabava-stupci">
          <section className="nabava-stupac" style={{ borderTop: `4px solid ${NAR_ST.trazeno.c}` }}>
            <h3>{t('Skladiste.fZaNaruciti', { n: zaNaruciti.length + cekaju.length })}</h3>
            {cekaju.map(karticaCeka)}
            {grupe.map((g) => (
              <div key={g.naziv || '?'} className={'dob-grupa' + (g.naziv ? '' : ' dob-nepoznat')}>
                <div className="dob-glava">
                  <span><b>{g.naziv || t('Pon.dobNepoznat')}</b><span className="meta"> · {t('Pon.dobDijelova', { n: g.dijelovi.length })}</span></span>
                  {g.naziv && <button type="button" className={'btn mali' + (upitZa === g.naziv ? ' sekund' : '')} onClick={() => setUpitZa(upitZa === g.naziv ? null : g.naziv)}>{t('Pon.btnPosaljiUpit')}</button>}
                </div>
                {g.naziv && upitZa === g.naziv && (
                  <NacrtUpita dobavljac={g.naziv} dijelovi={g.dijelovi} email={(dob && dob.emailovi && dob.emailovi[g.naziv]) || ''}
                    onZatvori={() => setUpitZa(null)} onPromjena={ucitajDob} />
                )}
                {g.dijelovi.map(kartica)}
                {!g.naziv && <p className="meta" style={{ margin: '4px 2px 0' }}>{t('Pon.dobPamtiSe')}</p>}
              </div>
            ))}
            {!zaNaruciti.length && !cekaju.length && prazno}
          </section>
          <section className="nabava-stupac" style={{ borderTop: `4px solid ${NAR_ST.naruceno.c}` }}>
            <h3>{t('Skladiste.fNaruceno', { n: naruceno.length })}</h3>
            {naruceno.length ? naruceno.map(kartica) : prazno}
          </section>
          <section className="nabava-stupac" style={{ borderTop: `4px solid ${NAR_ST.stiglo.c}` }}>
            <h3>{t('Skladiste.fStiglo', { n: stiglo.filter((n) => !stigaoZaVozilo(n)).length })}</h3>
            {stigloCeka.length ? stigloCeka.map(kartica) : (stigloGotovo.length + izdano.length ? null : prazno)}
            {stigloGotovo.length + izdano.length > 0 && (
              <div style={{ marginTop: 10 }}>
                <button type="button" className="btn sekund mali" onClick={() => setVidiGotovo(!vidiGotovo)}>
                  {vidiGotovo ? '▾' : '▸'} {t('Skladiste.kolUgradjeno', { n: stigloGotovo.length + izdano.length })}
                </button>
                {vidiGotovo && [...izdano, ...stigloGotovo].map(kartica)}
              </div>
            )}
          </section>
        </div>
        </>
      )}
    </Layout>
  )
}

// === Skladište → Izdatnice: utrošeni dijelovi na nalozima (svi nalozi skupno) ===
// === Pamćenje mjesta u popisu (Veljko 13.12.2026.) ===
// „Natrag" iz pregleda primke / naloga vraća na ISTO mjesto u popisu, ne na vrh.
// Na računalu se pomiče okvir .sadrzaj, na mobitelu (ovisno o širini) i cijela stranica — pamte se oba.
function zapamtiSkrol() {
  const el = document.querySelector('.sadrzaj')
  return { w: window.scrollY || 0, s: el ? el.scrollTop : 0 }
}
function vratiSkrol(poz) {
  if (!poz) return
  const postavi = () => {
    const el = document.querySelector('.sadrzaj')
    if (el) el.scrollTop = poz.s
    window.scrollTo(0, poz.w)
  }
  // dvaput: odmah i nakon iscrtavanja (slike/fontovi znaju pomaknuti visinu)
  requestAnimationFrame(() => { postavi(); setTimeout(postavi, 60) })
}
function naVrh() {
  const el = document.querySelector('.sadrzaj')
  if (el) el.scrollTop = 0
  window.scrollTo(0, 0)
}

const IZD_KLJUC = 'rn-izdatnice-popis'   // sessionStorage: filtri, otvoreni nalozi i položaj popisa izdatnica
function citajIzd() {
  try { return JSON.parse(sessionStorage.getItem(IZD_KLJUC) || 'null') || {} } catch { return {} }
}

export function SkladisteIzdatnice() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [spremljeno] = useState(citajIzd)   // stanje popisa prije odlaska na nalog
  const [q, setQ] = useState(spremljeno.q || '')
  const [samoNeposlane, setSamoNeposlane] = useState(!!spremljeno.samoNeposlane)
  const [otv, setOtv] = useState(spremljeno.otv || {})
  // Pogled: po nalogu (dosadašnji) | po vozilu | po kataloškom broju (tok dijelova 15.12.2026.)
  // | bez naloga (izdatnice vezane samo uz GB, čekaju ručno slanje — Toni 17.12.2026.; ?bez=1 otvara taj tab)
  const [pogled, setPogled] = useState(() => (new URLSearchParams(window.location.search).get('bez') ? 'bez' : (spremljeno.pogled || 'nalog')))
  const [bezNal, setBezNal] = useState(null)
  const ucitajBez = () => api.izdatniceBezNaloga().then(setBezNal).catch((e) => setGreska(e.message))
  useEffect(() => { api.izdatniceSve().then(setData).catch((e) => setGreska(e.message)); ucitajBez() }, [])
  // Filtri i otvoreni nalozi se pamte dok je kartica otvorena (povratak s naloga = isti prikaz).
  useEffect(() => {
    try { sessionStorage.setItem(IZD_KLJUC, JSON.stringify({ ...citajIzd(), q, samoNeposlane, otv, pogled })) } catch { /* nema spremišta */ }
  }, [q, samoNeposlane, otv, pogled])
  // Kad se popis učita, vrati se na mjesto gdje je bio (samo jednom, pa zaboravi položaj).
  const vracen = useRef(false)
  useEffect(() => {
    if (data === null || vracen.current) return
    vracen.current = true
    if (spremljeno.poz) {
      vratiSkrol(spremljeno.poz)
      try { sessionStorage.setItem(IZD_KLJUC, JSON.stringify({ ...citajIzd(), poz: null })) } catch { /* nema spremišta */ }
    }
  }, [data])
  const zapamtiPolozaj = () => {
    try { sessionStorage.setItem(IZD_KLJUC, JSON.stringify({ ...citajIzd(), q, samoNeposlane, otv, poz: zapamtiSkrol() })) } catch { /* nema spremišta */ }
  }
  const vidiNalog = korisnik?.uloga === 'voditelj' || korisnik?.uloga === 'poslovodja'

  const svi = data || []
  const qn = norm(q.trim())
  const vidljive = svi
    .filter((g) => !samoNeposlane || g.neposlano > 0)
    .filter((g) => !qn || norm([g.gb, g.broj_naloga, ...g.stavke.map((s) => `${s.artikl} ${s.kataloski || ''} ${s.sifra || ''}`)].join(' ')).includes(qn))
  const ukupno = vidljive.reduce((s, g) => s + (g.iznos || 0), 0)
  const neposlano = svi.reduce((s, g) => s + g.neposlano, 0)

  return (
    <Layout naslov={t('skl.izdatniceTab')}>
      {greska && <div className="greska">{greska}</div>}
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('Skladiste.izdatniceOpis')}</p>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
        <Cip akt={pogled === 'nalog'} onClick={() => setPogled('nalog')}>{t('Tok.poNalogu')}</Cip>
        <Cip akt={pogled === 'vozilo'} onClick={() => setPogled('vozilo')}>{t('Tok.poVozilu')}</Cip>
        <Cip akt={pogled === 'kat'} onClick={() => setPogled('kat')}>{t('Tok.poKataloskom')}</Cip>
        <Cip akt={pogled === 'bez'} onClick={() => setPogled('bez')}>{t('IzdBn.tab', { n: bezNal?.ceka?.length ?? 0 })}</Cip>
      </div>
      {pogled === 'bez' ? <IzdatniceBezNaloga data={bezNal} osvjezi={ucitajBez} />
        : pogled !== 'nalog' ? <DijeloviPoVozilu nacin={pogled} vidiNalog={vidiNalog} /> : <>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
        <Cip akt={!samoNeposlane} onClick={() => setSamoNeposlane(false)}>{t('Skladiste.izdSve', { n: svi.length })}</Cip>
        <Cip akt={samoNeposlane} onClick={() => setSamoNeposlane(true)}>{t('Skladiste.izdNijeUApross', { n: neposlano })}</Cip>
      </div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Skladiste.phTraziIzdatnice')} style={{ marginBottom: 6 }} />
      {data === null ? <Spinner /> : vidljive.length === 0 ? <p className="meta">{t('Skladiste.nemaIzdatnica')}</p> : (
        <>
          <p className="meta" style={{ margin: '4px 0 6px' }}>{sBold(t('Skladiste.ukupnoNaloga', { iznos: '\u0001', n: vidljive.length }), eur(ukupno))}</p>
          {vidljive.map((g) => (
            <div key={g.nalog_id} className="karta" style={{ padding: 0, marginTop: 8 }}>
              <div onClick={() => setOtv((p) => ({ ...p, [g.nalog_id]: !p[g.nalog_id] }))}
                style={{ cursor: 'pointer', padding: '8px 10px', display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
                <span><b>{otv[g.nalog_id] ? '▾' : '▸'} 🚚 GB {g.gb || '—'}</b><ZadnjiVozac gb={g.gb} />
                  <span className="meta"> · {g.broj_naloga || t('Skladiste.nalogBr', { id: g.nalog_id })} · {dHR(g.zadnja)}</span></span>
                <span>
                  <b>{eur(g.iznos)}</b>
                  <span className="meta"> · {t('skl.stavkiBr', { n: g.stavke.length })} · </span>
                  {g.neposlano > 0
                    ? <span style={{ color: '#b45309', fontWeight: 700 }}>{t('Skladiste.nijeUAprossu', { n: g.neposlano })}</span>
                    : <span style={{ color: '#047857', fontWeight: 700 }}>✓ Apross #{g.apross_brojevi.join(', #')}</span>}
                </span>
              </div>
              {otv[g.nalog_id] && (
                <div style={{ padding: '0 10px 8px' }}>
                  <table className="skl-tablica">
                    <thead><tr><th>{t('skl.artiklKratko')}</th><th className="num">{t('skl.kolicina')}</th><th className="num">{t('skl.iznos')}</th><th>Apross</th></tr></thead>
                    <tbody>
                      {g.stavke.map((s) => (
                        <tr key={s.id}>
                          <td>{s.artikl}{s.sifra ? <span className="meta"> · {s.sifra}</span> : ''}<div className="meta">{dHR(s.kreiran)}{s.kreirao ? ` · ${s.kreirao}` : ''}</div></td>
                          <td className="num">{broj(s.kolicina)} {s.jmj}</td>
                          <td className="num">{s.iznos != null ? eur(s.iznos) : ''}
                            {s.cijena != null && <div className="meta" style={{ fontSize: 11 }}>{eur(s.cijena)}/{s.jmj}{s.cijena_izvor ? ` · ${t('Skladiste.izvorCijene.' + s.cijena_izvor)}` : ''}</div>}</td>
                          <td>{s.apross_broj ? `#${s.apross_broj}` : (s.sifra ? '⏳' : t('Skladiste.bezSifre'))}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {vidiNalog && <Link className="btn sekund mali" style={{ marginTop: 6, display: 'inline-block' }} to={`/nalozi/${g.nalog_id}`} onClick={zapamtiPolozaj}>{t('Skladiste.otvoriNalog')}</Link>}
                </div>
              )}
            </div>
          ))}
        </>
      )}
      <div style={{ marginTop: 14 }}><TrosakPoVozilu /></div>
      </>}
    </Layout>
  )
}

// === Skladište → Stanje skladišta (zalihe iz Aprossa) ===
export default function SkladisteStanje() {
  const { t } = useT()
  return (
    <Layout naslov={t('skl.stanjeTab')}>
      <ZaliheAPROSS pocetnoOtvoreno />
    </Layout>
  )
}

// --- Zalihe iz APROSS-a (uživo) — proširiva kartica ---
function ZaliheAPROSS({ pocetnoOtvoreno = false }) {
  const { t } = useT()
  const [otvoreno, setOtvoreno] = useState(pocetnoOtvoreno)
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)
  const [q, setQ] = useState('')
  const [nule, setNule] = useState(false)          // prikaži i artikle sa stanjem 0
  const [otvSkl, setOtvSkl] = useState({})         // koja su skladišta proširena
  const lokacije = useLokacije()                   // police iz Inventure (šifra → R9-P5)

  const ucitaj = (opt = {}) => {
    setGreska(''); setRadi(true)
    api.arossZalihe({ nule: nule ? 1 : 0, osvjezi: opt.osvjezi ? 1 : 0 })
      .then((d) => setData(d)).catch((e) => setGreska(e.message)).finally(() => setRadi(false))
  }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { if (pocetnoOtvoreno) ucitaj() }, [])
  const prebaci = () => { const n = !otvoreno; setOtvoreno(n); if (n && data === null) ucitaj() }
  const prebaciNule = () => { const n = !nule; setNule(n); setRadi(true); setGreska(''); api.arossZalihe({ nule: n ? 1 : 0 }).then(setData).catch((e) => setGreska(e.message)).finally(() => setRadi(false)) }
  const prebaciSkl = (id) => setOtvSkl((p) => ({ ...p, [id]: !p[id] }))

  const s = q.trim().toLowerCase()
  const filtrirano = (arts) => {
    if (!s) return arts
    return arts.filter((a) => (a.naziv || '').toLowerCase().includes(s) || String(a.sifra).includes(s) || (a.kataloskiBroj || '').toLowerCase().includes(s))
  }
  const eur = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')

  return (
    <div className="karta" style={{ marginBottom: 14 }}>
      <div className="naslov-red" style={{ cursor: 'pointer' }} onClick={prebaci}>
        <h3 style={{ margin: 0 }}>{t('Skladiste.zalihe')} {otvoreno ? '▾' : '▸'}</h3>
        {otvoreno && <button className="btn mali" onClick={(e) => { e.stopPropagation(); ucitaj({ osvjezi: true }) }} disabled={radi}>{t('Skladiste.osvjezi')}</button>}
      </div>

      {otvoreno && (
        <div style={{ marginTop: 8 }}>
          {greska && <div className="greska">{greska}</div>}
          {radi && data === null && <Spinner />}
          {data && data.povezano === false && <p className="meta">{t('Skladiste.aprossNijePovezan')}</p>}
          {data && data.povezano && data.skladista.length === 0 && <p className="meta">{t('Skladiste.nemaZaliha')}</p>}
          {data && data.povezano && data.skladista.length > 0 && (
            <>
              {data.ima_cjenik
                ? <p className="meta" style={{ marginTop: 0, marginBottom: 6 }}>{sBold(t('Skladiste.vrijednostZaliha', { iznos: '\u0001' }), eur(data.vrijednost_ukupno))}</p>
                : <p className="meta" style={{ marginTop: 0, marginBottom: 6 }}>{t('Skladiste.cjenikNijeUvezen')}</p>}
              <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Skladiste.phTraziZalihe')} style={{ marginBottom: 6 }} />
              <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, marginBottom: 10, cursor: 'pointer' }}>
                <input type="checkbox" checked={nule} onChange={prebaciNule} /> {t('Skladiste.prikaziNule')}
              </label>
              {data.skladista.map((sk) => {
                const arts = filtrirano(sk.artikli)
                if (s && arts.length === 0) return null       // pri pretrazi skrij prazna skladišta
                const open = !!otvSkl[sk.sifra] || !!s          // pretraga automatski proširi
                return (
                  <div key={sk.sifra} style={{ marginBottom: 6, border: '1px solid var(--line, #eee)', borderRadius: 8 }}>
                    <div onClick={() => prebaciSkl(sk.sifra)} style={{ cursor: 'pointer', padding: '8px 10px', fontWeight: 700, display: 'flex', justifyContent: 'space-between' }}>
                      <span>{open ? '▾' : '▸'} {sk.naziv}</span>
                      <span className="meta">{t('Skladiste.naStanju', { kol: sk.kolicina ?? sk.ukupno, art: sk.artikala ?? sk.ukupno })}{data.ima_cjenik && sk.vrijednost != null ? ` · ${eur(sk.vrijednost)}` : ''}{s ? t('Skladiste.nadjeno', { n: arts.length }) : ''}</span>
                    </div>
                    {open && (
                      arts.length === 0 ? <p className="meta" style={{ padding: '0 10px 8px' }}>—</p> : (
                        <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                          <tbody>
                            {arts.map((a) => (
                              <tr key={a.sifra} style={{ borderTop: '1px solid var(--line, #eee)' }}>
                                <td style={{ padding: '4px 10px' }}>
                                  {a.naziv}
                                  {a.kataloskiBroj ? <span className="meta"> · {a.kataloskiBroj}</span> : ''}
                                  {data.ima_cjenik && a.vrijednost != null ? <span className="meta"> · {eur(a.vrijednost)}</span> : ''}
                                  <LokacijeArtikla sifra={a.sifra} lokacije={lokacije} />
                                </td>
                                <td style={{ padding: '4px 10px', textAlign: 'right', fontWeight: 700, whiteSpace: 'nowrap', color: a.stanje < 0 ? 'var(--crveno)' : 'inherit' }}>
                                  {a.stanje}{a.jmj ? ` ${a.jmj}` : ''}
                                </td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      )
                    )}
                  </div>
                )
              })}
            </>
          )}
        </div>
      )}
    </div>
  )
}

// Iznos retka = količina × cijena (null ako nema cijene).
// --- Trošak dijelova po vozilu (iz razduženja) — proširiva kartica ---
function TrosakPoVozilu() {
  const { t } = useT()
  const [otvoreno, setOtvoreno] = useState(false)
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)
  const [otv, setOtv] = useState({})

  const ucitaj = () => { setGreska(''); setRadi(true); api.trosakPoVozilu().then(setData).catch((e) => setGreska(e.message)).finally(() => setRadi(false)) }
  const prebaci = () => { const n = !otvoreno; setOtvoreno(n); if (n && data === null) ucitaj() }
  const eur = (n) => (n == null ? '—' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')

  return (
    <div className="karta" style={{ marginBottom: 14 }}>
      <div className="naslov-red" style={{ cursor: 'pointer' }} onClick={prebaci}>
        <h3 style={{ margin: 0 }}>{t('Skladiste.trosakNaslov')} {otvoreno ? '▾' : '▸'}</h3>
        {otvoreno && <button className="btn mali" onClick={(e) => { e.stopPropagation(); ucitaj() }} disabled={radi}>{t('Skladiste.osvjezi')}</button>}
      </div>
      {otvoreno && (
        <div style={{ marginTop: 8 }}>
          {greska && <div className="greska">{greska}</div>}
          {radi && data === null && <Spinner />}
          {data && (data.redovi || []).length === 0 && <p className="meta">{t('Skladiste.nemaRazduzenih')}</p>}
          {data && (data.redovi || []).length > 0 && (
            <>
              <p className="meta" style={{ marginTop: 0 }}>{sBold(t('Skladiste.ukupnoRazduzeno', { iznos: '\u0001' }), eur(data.ukupno_eur))}</p>
              {data.redovi.map((r) => (
                <div key={r.gb} style={{ border: '1px solid var(--line, #eee)', borderRadius: 8, marginBottom: 6 }}>
                  <div onClick={() => setOtv((p) => ({ ...p, [r.gb]: !p[r.gb] }))} style={{ cursor: 'pointer', padding: '8px 10px', display: 'flex', justifyContent: 'space-between', fontWeight: 700 }}>
                    <span>{otv[r.gb] ? '▾' : '▸'} 🚚 GB {r.gb}<ZadnjiVozac gb={r.gb} /></span>
                    <span>{eur(r.iznos)} <span className="meta" style={{ fontWeight: 400 }}>· {t('skl.stavkiBr', { n: r.stavki })}</span></span>
                  </div>
                  {otv[r.gb] && (
                    <table style={{ width: '100%', borderCollapse: 'collapse', fontSize: 13 }}>
                      <tbody>
                        {r.stavke.map((s, i) => (
                          <tr key={i} style={{ borderTop: '1px solid var(--line, #eee)' }}>
                            <td style={{ padding: '4px 10px' }}>{s.artikl}<span className="meta"> · {s.datum || ''}{s.dobavljac ? ' · ' + s.dobavljac : ''}</span></td>
                            <td style={{ padding: '4px 10px', textAlign: 'right', whiteSpace: 'nowrap' }}>{s.kolicina} × {eur(s.cijena)} = <b>{eur(s.iznos)}</b></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>
              ))}
            </>
          )}
        </div>
      )}
    </div>
  )
}

// Generička tražilica s padajućim rezultatima (artikl / dobavljač iz Aprossa).
// onKreiraj(q) — opcionalno: ponudi kreiranje novog zapisa (vrati kreirani objekt).
// `umetnuto`: popis rezultata NE lebdi preko sadržaja ispod (gura ga prema dolje) — za obrasce gdje su
// gumbi odmah ispod polja; `praznoTekst(q)`: što piše kad nema rezultata (umjesto „Nema rezultata.").
function Trazilica({ placeholder, trazi, opis, onPick, pocetni = '', onKreiraj, onTipka, oznaka, kreirajTekst, umetnuto, praznoTekst }) {
  const { t } = useT()
  const [q, setQ] = useState(pocetni)
  const [rez, setRez] = useState([])
  const [open, setOpen] = useState(false)
  const [radi, setRadi] = useState(false)
  const [kreiram, setKreiram] = useState(false)
  const tref = useRef(null)
  const run = (v) => {
    setQ(v); setOpen(true); setRadi(true)
    clearTimeout(tref.current)
    tref.current = setTimeout(async () => {
      try { setRez(await trazi(v)) } catch { setRez([]) } finally { setRadi(false) }
    }, 300)
  }
  const kreiraj = async () => {
    if (!onKreiraj || !q.trim() || kreiram) return
    setKreiram(true)
    try { const it = await onKreiraj(q.trim()); if (it) { setQ(opis(it)); setOpen(false) } }
    finally { setKreiram(false) }
  }
  return (
    <div style={{ position: 'relative' }}>
      <input value={q} placeholder={placeholder}
        onChange={(e) => { run(e.target.value); onTipka && onTipka(e.target.value) }}
        onFocus={() => { setOpen(true); if (!rez.length) run(q) }}
        style={{ width: '100%', boxSizing: 'border-box' }} />
      {open && (
        <div style={{ position: umetnuto ? 'static' : 'absolute', marginTop: umetnuto ? 4 : 0, zIndex: 20, background: 'var(--karta, #fff)', border: '1px solid var(--line, #ccc)', borderRadius: 8, width: '100%', boxSizing: 'border-box', maxHeight: 220, overflowY: 'auto', boxShadow: umetnuto ? 'none' : '0 4px 12px rgba(0,0,0,.12)' }}>
          {radi && <div className="meta" style={{ padding: 8 }}>{t('Skladiste.trazim')}</div>}
          {!radi && rez.length === 0 && <div className="meta" style={{ padding: 8 }}>{praznoTekst && q.trim() ? praznoTekst(q.trim()) : t('Skladiste.nemaRezultata')}</div>}
          {rez.map((it, i) => (
            <div key={i} onClick={() => { onPick(it); setQ((oznaka || opis)(it)); setOpen(false) }}
              style={{ padding: '6px 8px', cursor: 'pointer', borderTop: i ? '1px solid var(--line, #eee)' : 'none', fontSize: 13 }}>
              {opis(it)}
            </div>
          ))}
          {onKreiraj && q.trim() && (
            <div onClick={kreiraj}
              style={{ padding: '7px 8px', cursor: 'pointer', borderTop: '1px solid var(--line, #eee)', fontSize: 13, color: 'var(--plava, #2563eb)', fontWeight: 600 }}>
              {kreiram ? t('Skladiste.kreiram') : kreirajTekst ? kreirajTekst(q.trim()) : t('Skladiste.kreirajNovi', { q: q.trim() })}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

// Slanje spremljene primke u Apross (mapiranje na prave šifre + primka/kreiraj).
function PosaljiUApross({ primka, onPoslano, vecPoslana, vlasnik, onPonisteno, otvoreno }) {
  const { t } = useT()
  const danas = new Date().toISOString().slice(0, 10)
  const [skl, setSkl] = useState([])
  const [sklId, setSklId] = useState('2')   // sve ide preko skladišta 2 „Roba" (Toni 17.11.2026.)
  // Primka već ima Apross partnera (odabran pri unosu) → odmah je to dobavljač.
  const [dob, setDob] = useState(() => (primka.dobavljac_sifra ? { sifra: primka.dobavljac_sifra, naziv: primka.dobavljac } : null))
  const [broj, setBroj] = useState(primka.broj_otpremnice || ('w' + primka.id))
  const [datum, setDatum] = useState(primka.datum || danas)
  // Stavka s već upisanom šifrom artikla odmah je povezana s tim Apross artiklom.
  const [mape, setMape] = useState(() => (primka.stavke || []).map((s) => ({
    artikl: s.sifra ? { sifra: s.sifra, naziv: s.artikl } : null, kolicina: s.kolicina || 1, cijena: s.cijena ?? '' })))
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)
  const [otv, setOtv] = useState(!!otvoreno)
  const kartaRef = useRef(null)
  // Otvoreno odmah nakon „Spremi i pošalji" → pomakni ekran na slanje u Apross.
  useEffect(() => { if (otvoreno && kartaRef.current) kartaRef.current.scrollIntoView({ behavior: 'smooth', block: 'start' }) }, [])

  useEffect(() => { if (otv && skl.length === 0) api.arossSkladistaPopis().then((d) => setSkl(d || [])).catch(() => {}) }, [otv])

  // Stara primka bez Apross partnera: server ga spoji po nazivu s otpremnice (samo
  // jednoznačan pogodak, „JEKLOTEHNA-TING" → „JEKLOTEHNA TING d.o.o."); inače bira korisnik.
  useEffect(() => {
    if (!otv || dob || !primka.dobavljac) return
    api.arossPartnerUskladi(primka.dobavljac).then((p) => { if (p && p.sifra) setDob(p) }).catch(() => {})
  }, [otv])

  // Kad se otvori: predloži Apross artikl po KATALOŠKOM BROJU za svaku stavku (samo
  // jednoznačan pogodak). Ne dira stavke koje je korisnik već sam povezao.
  const [predlozeno, setPredlozeno] = useState(null)   // broj predloženih; null dok traje
  useEffect(() => {
    if (!otv || predlozeno !== null) return
    const tekstovi = (primka.stavke || []).map((s) => s.artikl || '')
    if (!tekstovi.length) { setPredlozeno(0); return }
    api.arossPredloziArtikle(tekstovi).then((r) => {
      const pr = (r && r.prijedlozi) || []
      setMape((m) => m.map((x, i) => (x.artikl || !pr[i] ? x : { ...x, artikl: pr[i], predlozen: true })))
      setPredlozeno(pr.filter(Boolean).length)
    }).catch(() => setPredlozeno(0))
  }, [otv])

  if (primka.apross_broj) {
    return <div className="karta" style={{ marginTop: 10, borderLeft: '4px solid var(--zelena, green)' }}>
      {sBold(t('Skladiste.poslanoPrimka', { broj: '\u0001' }), '#' + primka.apross_broj)}
      {/* Vlasnik: makni Apross broj (npr. poslano u testnu bazu) da se primka pošalje ponovno. */}
      {vlasnik && (
        <button className="btn sekund mali" style={{ marginLeft: 10 }}
          onClick={() => {
            if (!window.confirm(t('Skladiste.ponistiPitanje', { broj: primka.apross_broj }))) return
            api.arossPonistiPrimku(primka.id).then(() => onPonisteno && onPonisteno()).catch((e) => alert(e.message))
          }}>{t('Skladiste.ponistiApross')}</button>
      )}
    </div>
  }

  // Storno račun / odobrenje (povrat dobavljaču): Apross API ga ne prima kao primku →
  // skladištar ga upiše u Apross ručno i ovdje označi obrađeno (08.12.2026.).
  const storno = primka.je_storno || mape.some((m) => Number(m.kolicina) < 0)
  if (storno) {
    const oznaci = (ponisti) => {
      setRadi(true); setGreska('')
      api.primkaStornoObradjeno(primka.id, ponisti).then((p) => onPoslano && onPoslano(null, p))
        .catch((e) => setGreska(e.message)).finally(() => setRadi(false))
    }
    return <div className="karta" style={{ marginTop: 10, borderLeft: `4px solid ${primka.storno_obradjen ? 'var(--zelena, green)' : '#b45309'}` }} ref={kartaRef}>
      <h3 style={{ margin: 0 }}>↩️ {t('Skladiste.stornoNaslov')}</h3>
      {primka.storno_obradjen
        ? <p style={{ margin: '6px 0 0', color: '#047857', fontWeight: 700 }}>✓ {t('Skladiste.stornoObradjen', { d: new Date(primka.storno_obradjen).toLocaleDateString('hr-HR') })}</p>
        : <p style={{ margin: '6px 0 0' }}>{t('Skladiste.stornoUputa')}</p>}
      {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
      <div style={{ marginTop: 8 }}>
        {primka.storno_obradjen
          ? <button className="btn sekund mali" disabled={radi} onClick={() => oznaci(true)}>{t('Skladiste.stornoPonisti')}</button>
          : <button className="btn" disabled={radi} onClick={() => oznaci(false)}>{radi ? '…' : t('Skladiste.stornoOznaci')}</button>}
      </div>
    </div>
  }

  const postaviMapu = (i, patch) => setMape((m) => m.map((x, j) => (j === i ? { ...x, ...patch } : x)))

  // Stavke bez Apross artikla se pri slanju same otvore kao novi artikli (naziv + kat. broj
  // s otpremnice) — opcija 2, Toni 17.11.2026.
  const nepovezane = mape.map((m, i) => (!m.artikl && Number(m.kolicina) > 0 ? i : -1)).filter((i) => i >= 0)

  const posalji = async () => {
    setGreska('')
    if (vecPoslana) return setGreska(t('Skladiste.vecUAprossu', { broj: primka.broj_otpremnice, apross: vecPoslana.apross_broj }))
    if (!sklId) return setGreska(t('Skladiste.odaberiSkladiste'))
    if (!dob) return setGreska(t('Skladiste.odaberiDobavljaca'))
    setRadi(true)
    try {
      let m2 = mape
      if (nepovezane.length) {
        const st = primka.stavke || []
        const r = await api.arossNoviArtikli(nepovezane.map((i) => st[i]?.artikl || ''), nepovezane.map((i) => st[i]?.jedinica || 'kom'))
        const novi = (r && r.artikli) || []
        m2 = mape.map((x, i) => { const k = nepovezane.indexOf(i); return k >= 0 && novi[k] ? { ...x, artikl: novi[k], predlozen: false } : x })
        setMape(m2)
      }
      const stavke = m2.map((m, idx) => ({ m, idx })).filter(({ m }) => m.artikl && Number(m.kolicina) > 0)
        .map(({ m, idx }) => ({ sifraArtikla: m.artikl.sifra, kolicina: Number(m.kolicina), cijena: Number(m.cijena) || 0, idx }))
      if (!stavke.length) { setGreska(t('Skladiste.nemaStavkiZaSlanje')); return }
      const r = await api.arossPosaljiPrimku({ broj_primke: broj, sifra_dobavljaca: dob.sifra, datum, sifra_skladista: Number(sklId), stavke, napomena: primka.napomena || null, primka_id: primka.id })
      onPoslano && onPoslano(r.erp_broj_primke)
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  return (
    <div className="karta" style={{ marginTop: 10 }} ref={kartaRef}>
      <div className="naslov-red" style={{ cursor: 'pointer' }} onClick={() => setOtv(!otv)}>
        <h3 style={{ margin: 0 }}>{t('Skladiste.posaljiApross')} {otv ? '▾' : '▸'}</h3>
      </div>
      {otv && (
        <div style={{ marginTop: 8 }}>
          {greska && <div className="greska">{greska}</div>}
          <label className="meta">{t('Skladiste.skladiste')}</label>
          <select value={sklId} onChange={(e) => setSklId(e.target.value)} style={{ width: '100%', marginBottom: 8 }}>
            <option value="">{t('Skladiste.odaberiSkladisteOpcija')}</option>
            {skl.map((s) => <option key={s.sifra} value={s.sifra}>{s.naziv}</option>)}
          </select>

          <label className="meta">{t('skl.dobavljac')}</label>
          <div style={{ marginBottom: 8 }}>
            <Trazilica placeholder={t('Skladiste.phTraziDobavljaca')} pocetni={primka.dobavljac || ''}
              trazi={(q) => api.arossPartneri(q)} opis={(p) => `${p.naziv}${p.mjesto ? ' · ' + p.mjesto : ''}`}
              onPick={setDob} onTipka={() => setDob(null)} />
            {dob && <div className="meta" style={{ marginTop: 4, color: 'var(--zelena, green)' }}>{t('Skladiste.dobavljacOdabran', { naziv: dob.naziv, sifra: dob.sifra })}</div>}
          </div>

          <div style={{ display: 'flex', gap: 8, marginBottom: 10 }}>
            <div style={{ flex: 1 }}>
              <label className="meta">{t('Skladiste.brojPrimke')}</label>
              <input value={broj} onChange={(e) => setBroj(e.target.value)} style={{ width: '100%', boxSizing: 'border-box' }} />
            </div>
            <div style={{ flex: 1 }}>
              <label className="meta">{t('skl.datum')}</label>
              <input type="date" value={datum} onChange={(e) => setDatum(e.target.value)} style={{ width: '100%', boxSizing: 'border-box' }} />
            </div>
          </div>

          <label className="meta">{t('Skladiste.stavkePoveziNaslov')}</label>
          <p className="meta" style={{ margin: '2px 0 8px' }}>
            {predlozeno === null ? t('Skladiste.trazimPoKataloskom')
              : t('Skladiste.predlozenoPoKataloskom', { n: predlozeno, uk: (primka.stavke || []).length })}
          </p>
          {/* Jedna stavka = jedan redak: s otpremnice | Apross artikl | količina | cijena */}
          <div className="primka-red primka-zaglavlje meta">
            <span>#</span><span>{t('Skladiste.zSOtpremnice')}</span><span>{t('Skladiste.zAprossArtikl')}</span><span>{t('Skladiste.zKol')}</span><span>{t('Skladiste.zCijenaEur')}</span>
          </div>
          {(primka.stavke || []).map((s, i) => {
            const a = mape[i].artikl
            return (
              <div key={i} className="primka-red" style={{ background: a ? (mape[i].predlozen ? 'rgba(37,99,235,.06)' : 'rgba(22,163,74,.06)') : undefined }}>
                <span className="meta">{i + 1}</span>
                <span className="primka-naziv" title={s.artikl}>{s.artikl} <span className="meta">· {String(s.kolicina ?? '').replace('.', ',')} {s.jedinica || t('Skladiste.kom')}</span></span>
                <span style={{ minWidth: 0 }}>
                  {a ? (
                    <span className="primka-naziv" title={a.naziv} style={{ color: mape[i].predlozen ? 'var(--plava, #2563eb)' : 'var(--zelena, green)' }}>
                      {mape[i].predlozen ? '🔎 ' : '✓ '}<b>{a.sifra}</b> · {a.naziv}{a.kataloskiBroj ? ' · ' + a.kataloskiBroj : ''}
                      <span className="x" style={{ cursor: 'pointer', marginLeft: 6 }} title={t('Skladiste.makniPoveziDrugi')}
                        onClick={() => postaviMapu(i, { artikl: null, predlozen: false })}>✕</span>
                    </span>
                  ) : (
                    <Trazilica placeholder={t('Skladiste.phTraziAprossArtikl')} pocetni={s.artikl || ''}
                      trazi={(q) => api.arossArtikliTrazi(q)}
                      opis={(x) => `${x.sifra} · ${x.naziv}${x.kataloskiBroj ? ' · ' + x.kataloskiBroj : ''}`}
                      onPick={(x) => postaviMapu(i, { artikl: x, predlozen: false })}
                      onKreiraj={async (naziv) => {
                        const r = await api.arossKreirajArtikl({ naziv, jmj: s.jedinica || 'kom' })
                        if (r && r.artikl) { postaviMapu(i, { artikl: r.artikl }); return r.artikl }
                        return null
                      }} />
                  )}
                </span>
                <input type="number" step="any" value={mape[i].kolicina} onChange={(e) => postaviMapu(i, { kolicina: e.target.value })} />
                <input type="number" step="any" value={mape[i].cijena} onChange={(e) => postaviMapu(i, { cijena: e.target.value })} />
              </div>
            )
          })}

          {greska && <div className="greska" style={{ marginBottom: 8 }}>{greska}</div>}
          {nepovezane.length > 0 && (
            <p className="meta" style={{ margin: '6px 0' }}>
              {nepovezane.length === 1 ? t('Skladiste.nepovezanaJedna', { n: nepovezane.length }) : t('Skladiste.nepovezanaVise', { n: nepovezane.length })}
            </p>
          )}
          <button className="btn" disabled={radi} onClick={posalji}>{radi ? t('Skladiste.saljem') : t('Skladiste.posaljiApross')}</button>
          <p className="meta" style={{ marginBottom: 0 }}>{t('Skladiste.aprossDodjeljuje')}</p>
        </div>
      )}
    </div>
  )
}

// Jedinična cijena nakon rabata (#872). Spremljena stavka (ima cijena_bez_rabata) već nosi
// cijenu nakon rabata; u obrascu je `cijena` cijena s otpremnice PRIJE rabata.
function netoCijena(s) {
  const c = parseFloat(s.cijena)
  if (isNaN(c)) return null
  if (s.cijena_bez_rabata != null) return c
  const r = parseFloat(String(s.rabat ?? '').replace(',', '.'))
  return (!isNaN(r) && r > 0 && r < 100) ? c * (1 - r / 100) : c
}
function redIznos(s) {
  const c = netoCijena(s); const k = parseFloat(s.kolicina)
  if (c == null) return null
  return c * (isNaN(k) ? 1 : k)
}
// Zbroj svih redaka (null ako nijedan nema cijenu).
function zbrojStavki(stavke) {
  let s = 0; let ima = false
  for (const st of (stavke || [])) {
    const r = redIznos(st)
    if (r != null) { s += r; ima = true }
  }
  return ima ? s : null
}
const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
// Broj s hrvatskim decimalnim zarezom (bez prisilnih decimala): 2 → "2", 1.5 → "1,5"
const broj = (n) => (n == null || n === '' || isNaN(Number(n)) ? (n ?? '') : Number(n).toLocaleString('hr-HR'))
const datumHR = (d) => (d ? d.split('-').reverse().join('.') + '.' : '')
// mala slova bez dijakritika — za pretragu neosjetljivu na kvačice
const norm = (s) => (s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')

function praznaPrimka() {
  return { dobavljac: '', dobavljac_sifra: null, dobavljac_procitano: '', dobKljuc: 0, broj_otpremnice: '', datum: '', napomena: '', narucio_id: '', fotografije: [], stavke: [] }
}

// === Skladište → Primke (otpremnice dobavljača) ===
export function SkladistePrimke() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const [lista, setLista] = useState(null)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [nova, setNova] = useState(null)       // objekt forme ili null (zatvoreno)
  const [detalj, setDetalj] = useState(null)   // otvorena primka (pregled) ili null
  const pozPopisa = useRef(null)               // gdje je popis bio kad se otvorila primka
  const zadnjaOtvorena = useRef(null)          // id primke iz koje se vratilo (kratko istaknuta)
  const [istaknuta, setIstaknuta] = useState(null)
  const otvoriDetalj = (p) => { pozPopisa.current = zapamtiSkrol(); setDetalj(p); requestAnimationFrame(naVrh) }
  // Povratak iz pregleda na popis → isto mjesto u popisu, ne vrh (Veljko 13.12.2026.)
  useEffect(() => {
    if (detalj || nova || !pozPopisa.current) return
    vratiSkrol(pozPopisa.current)
    pozPopisa.current = null
    if (zadnjaOtvorena.current) {
      setIstaknuta(zadnjaOtvorena.current)
      const id = setTimeout(() => setIstaknuta(null), 1500)
      return () => clearTimeout(id)
    }
  }, [detalj, nova])
  useEffect(() => { if (detalj) zadnjaOtvorena.current = detalj.id }, [detalj])
  const [otvoriApross, setOtvoriApross] = useState(false)   // nakon „Spremi i pošalji" — slanje odmah otvoreno
  const [q, setQ] = useState('')               // pretraga po artiklu (i dobavljaču/broju)
  const [narucitelji, setNarucitelji] = useState([])
  const [dodajem, setDodajem] = useState(false)   // učitavanje stranice
  const [citam, setCitam] = useState(false)       // AI čita
  const [spremam, setSpremam] = useState(false)
  const fileRef = useRef(null)
  const galRef = useRef(null)   // „Iz galerije" (pune rezolucije, više stranica odjednom)

  // Narudžbe dijelova (kartica „Naručeni dijelovi") — stavka primke se veže na narudžbu.
  const [narudzbe, setNarudzbe] = useState([])
  const ucitajNarudzbe = () => api.narudzbe().then((d) => setNarudzbe((Array.isArray(d) ? d : []).filter((n) => n.status !== 'za_izdati' && n.status !== 'izdano'))).catch(() => {})
  const ucitaj = () => { ucitajNarudzbe(); return api.primke().then(setLista).catch((e) => setGreska(e.message)) }
  useEffect(() => { ucitaj(); api.narucitelji().then(setNarucitelji).catch(() => {}) }, [])
  // ?primka=ID (poveznica s „Ušlo, nije izašlo") → odmah otvori tu primku
  useEffect(() => {
    const id = Number(new URLSearchParams(window.location.search).get('primka'))
    const p = id && (lista || []).find((x) => x.id === id)
    if (p && !detalj) {
      setDetalj(p)
      window.history.replaceState(window.history.state, '', window.location.pathname)   // samo jednom
    }
  }, [lista])
  // Ima li popisa Apross partnera? Ako ima, dobavljač se SAMO bira s njega (Toni 03.12.2026.).
  const [aprossDobavljaci, setAprossDobavljaci] = useState(false)
  useEffect(() => { api.arossPartneri('').then((l) => setAprossDobavljaci(Array.isArray(l) && l.length > 0)).catch(() => {}) }, [])
  const [mijenjaDob, setMijenjaDob] = useState(false)
  const spremiDobavljaca = async (par) => {
    setGreska('')
    try {
      const p = await api.azurirajPrimku(detalj.id, { dobavljac: par.naziv, dobavljac_sifra: par.sifra })
      setDetalj(p); setLista((l) => (l || []).map((x) => (x.id === p.id ? p : x))); setMijenjaDob(false)
    } catch (err) { setGreska(err.message) }
  }

  const zapocni = () => { pozPopisa.current = null; odbijene.current = new Set(); setGreska(''); setPoruka(''); setDetalj(null); setNova(praznaPrimka()); setSpajanje(null) }
  const odustani = () => { setNova(null); setCitam(false); setDodajem(false); setSpajanje(null) }

  // Jedna ili više stranica (kamera = 1, galerija = više odjednom, redom kako su odabrane).
  const dodajStranicu = async (e) => {
    const files = Array.from((e.target.files) || [])
    e.target.value = ''
    if (!files.length) return
    setGreska(''); setDodajem(true)
    const premale = []
    try {
      for (const file of files) {
        const fd = new FormData()
        fd.append('slika', file)
        const r = await api.uploadStranicaOtpremnice(fd)
        setNova((p) => ({ ...p, fotografije: [...p.fotografije, r.foto] }))
        // Neki Androidi kamerom iz preglednika daju samo 480×640 — AI to ne može pročitati.
        if (r.sirina && r.visina && Math.max(r.sirina, r.visina) < 1200) premale.push(`${r.sirina}×${r.visina}`)
      }
      if (premale.length) {
        setGreska(t('Skladiste.premalaRezolucija', { dim: premale.join(', ') }))
      }
    } catch (err) {
      setGreska(err.message)
    } finally {
      setDodajem(false)
    }
  }
  const makniStranicu = (i) => setNova((p) => ({ ...p, fotografije: p.fotografije.filter((_, j) => j !== i) }))

  // Prijedlog spajanja otpremnice s narudžbama (null = nema). Potvrda upiše raspored
  // „za" (GB/skladište + narudžba) na stavke; status narudžbe se mijenja tek spremanjem primke.
  const [spajanje, setSpajanje] = useState(null)
  const potvrdiSpajanje = () => {
    const odabrani = (spajanje || []).filter((x) => x.da)
    setNova((p) => {
      const stavke = p.stavke.map((s, i) => {
        const moji = odabrani.filter((x) => x.idx === i)
        if (!moji.length) return s
        const za = (s.za || []).filter((z) => !z.narudzba_id && (z.gb || z.skladiste))
        const nove = moji.map((x) => ({ gb: x.skladiste ? '' : (x.gb || ''), skladiste: !!x.skladiste, kolicina: x.kolicina, narudzba_id: x.narudzba_id }))
        return { ...s, za: [...nove, ...za] }
      })
      return { ...p, stavke }
    })
    setPoruka(t('Skladiste.spSpojeno', { n: odabrani.length }))
    setSpajanje(null)
  }

  // PRIMKA SAMA VEŽE NARUDŽBE (Toni 17.12.2026., hodogram naručivanja): čim se stavke promijene
  // (čitanje otpremnice ILI ručni upis), server kaže koja stavka pokriva koju otvorenu narudžbu.
  // SIGURNO (ista šifra / kataloški broj) se veže SAMO — GB ili 📦 skladište dolaze iz narudžbe i za
  // tu stavku se ništa ne upisuje. Nesigurno (sličan naziv) ostaje prijedlog s kvačicom.
  // Ručni odabir skladištara se nikad ne dira; vezu koju makne više ne nudimo.
  const odbijene = useRef(new Set())
  const spRed = useRef(0)
  const rucno = (s) => (s.za || []).filter((z) => !z._auto && (z.narudzba_id || (z.gb || '').trim() || z.skladiste))
  const imaOtvorenih = narudzbe.some((n) => ['trazeno', 'naruceno', 'djelomicno'].includes(n.status))
  const kljucSp = nova && imaOtvorenih ? JSON.stringify([nova.dobavljac_sifra || nova.dobavljac || '',
    nova.stavke.map((s) => [s.artikl, s.sifra, s.kolicina, rucno(s).map((z) => z.narudzba_id || 'r')])]) : ''
  useEffect(() => {
    if (!kljucSp || !nova.stavke.some((s) => (s.artikl || '').trim() || s.sifra)) return undefined
    const tm = setTimeout(() => {
      const stavke = nova.stavke
      const br = ++spRed.current
      api.prijedlogSpajanja({
        dobavljac: nova.dobavljac || nova.dobavljac_procitano || null, dobavljac_sifra: nova.dobavljac_sifra || null,
        stavke: stavke.map((s) => ({ artikl: s.artikl || '', kolicina: brojKol(s.kolicina) || 1, sifra: s.sifra ? Number(s.sifra) : null })),
        iskljuci: [...odbijene.current, ...stavke.flatMap((s) => rucno(s).map((z) => z.narudzba_id).filter(Boolean))],
      }).then((l) => {
        if (br !== spRed.current || !Array.isArray(l)) return
        setNova((p) => (p ? {
          ...p,
          stavke: p.stavke.map((s, i) => {
            if (rucno(s).length) return s
            const sig = l.filter((x) => x.idx === i && x.sigurno)
            const stari = (s.za || []).filter((z) => z._auto)
            if (stari.length === sig.length && stari.every((z, j) => z.narudzba_id === sig[j].narudzba_id && brojKol(z.kolicina) === sig[j].kolicina)) return s
            return { ...s, za: sig.map((x) => ({ gb: x.skladiste ? '' : (x.gb || ''), skladiste: !!x.skladiste, kolicina: x.kolicina, narudzba_id: x.narudzba_id, _auto: true })) }
          }),
        } : p))
        const nes = l.filter((x) => !x.sigurno && stavke[x.idx] && !rucno(stavke[x.idx]).length)
        setSpajanje(nes.length ? nes.map((x) => ({ ...x, da: true })) : null)
      }).catch(() => {})
    }, 900)
    return () => clearTimeout(tm)
  }, [kljucSp])
  // Skladištar je dirnuo raspored stavke → više nije „automatski"; maknutu vezu ne nudimo ponovno.
  const postaviZa = (i, za) => setNova((p) => {
    (p.stavke[i]?.za || []).filter((z) => z._auto && z.narudzba_id && !za.some((y) => y.narudzba_id === z.narudzba_id))
      .forEach((z) => odbijene.current.add(z.narudzba_id))
    return { ...p, stavke: p.stavke.map((s, j) => (j === i ? { ...s, za: za.map(({ _auto, ...z }) => z) } : s)) }
  })
  const nadjeno = nova ? nova.stavke.filter((s) => (s.za || []).some((z) => z.narudzba_id)).length : 0

  const procitaj = async () => {
    if (!nova.fotografije.length) { setGreska(t('skl.bezStranica')); return }
    setGreska(''); setPoruka(''); setCitam(true)
    try {
      const r = await api.procitajOtpremnicu(nova.fotografije)
      if (!r.ai) { setPoruka(t('skl.aiNedostupan')); return }
      setNova((p) => ({
        ...p,
        // Dobavljač = Apross partner koji je server pronašao za pročitani naziv; ako nije
        // pronađen, ostaje prethodno odabrani (ili prazno pa korisnik bira s popisa).
        dobavljac: r.dobavljac || (p.dobavljac_sifra ? p.dobavljac : ''),
        dobavljac_sifra: r.dobavljac_sifra || (r.dobavljac ? null : p.dobavljac_sifra),
        dobavljac_procitano: r.dobavljac_procitano || '',
        dobKljuc: (p.dobKljuc || 0) + 1,
        broj_otpremnice: r.broj_otpremnice || p.broj_otpremnice || '',
        datum: r.datum || p.datum || '',
        stavke: (r.stavke && r.stavke.length ? r.stavke : p.stavke).map((s, i) => ({
          artikl: s.artikl || '', kolicina: s.kolicina ?? 1,
          jedinica: s.jedinica || 'kom', cijena: s.cijena_bez_rabata ?? s.cijena ?? '',
          rabat: s.rabat ?? '',
          za: p.stavke[i]?.za || [],
          sifra: p.stavke[i]?.sifra ?? '',
        })),
      }))
      // Spajanje s otvorenim narudžbama radi efekt „primka sama veže narudžbe" čim se stavke upišu.
      // Duga otpremnica: reci koliko je stranica pročitano; ako neka fali — jasno upozorenje.
      if (r.upozorenje) setGreska(r.upozorenje)
      else if (r.stranica_ukupno > 1) {
        setPoruka(t('Skladiste.procitanoStranica', {
          p: r.stranica_procitano ?? r.stranica_ukupno, u: r.stranica_ukupno, n: (r.stavke || []).length,
        }))
      }
    } catch (err) {
      setGreska(err.message)
    } finally {
      setCitam(false)
    }
  }

  const postaviPolje = (polje, vrijednost) => setNova((p) => ({ ...p, [polje]: vrijednost }))
  const postaviStavku = (i, polje, vrijednost) => setNova((p) => {
    const stavke = p.stavke.map((s, j) => (j === i ? { ...s, [polje]: vrijednost } : s))
    return { ...p, stavke }
  })
  const dodajStavku = () => setNova((p) => ({ ...p, stavke: [...p.stavke, praznaStavka()] }))
  const makniStavku = (i) => setNova((p) => ({ ...p, stavke: p.stavke.filter((_, j) => j !== i) }))

  // „📤 Spremi i pošalji u Apross" (Toni 01.12.2026.): spremi pa odmah otvori primku s
  // otvorenim slanjem u Apross (provjera dobavljača/artikala ostaje prije konačnog slanja).
  const spremi = async (iUApross = false) => {
    setGreska('')
    const narId = nova.narucio_id ? parseInt(nova.narucio_id, 10) : null
    const stavke = nova.stavke
      .filter((s) => (s.artikl || '').trim())
      .map((s) => ({
        artikl: s.artikl.trim(),
        kolicina: parseFloat(s.kolicina) || 1,
        jedinica: (s.jedinica || 'kom').trim() || 'kom',
        cijena: s.cijena === '' || s.cijena == null ? null : parseFloat(s.cijena),
        // Rabat %: server iz cijene (prije rabata) i rabata sam izračuna cijenu nakon rabata.
        rabat: s.rabat === '' || s.rabat == null ? null : parseFloat(String(s.rabat).replace(',', '.')),
        narucio_id: narId,
        za: zaCisto(s.za),
        sifra: s.sifra ? parseInt(s.sifra, 10) : null,
        os: !!s.os,
      }))
    // Dobavljač mora biti postojeći Apross partner (Toni 03.12.2026.), ne slobodan tekst.
    if (nova.dobavljac.trim() && !nova.dobavljac_sifra && aprossDobavljaci) {
      setGreska(t('Skladiste.dobOdaberiSPopisa')); return
    }
    const telo = {
      dobavljac: nova.dobavljac.trim() || null,
      dobavljac_sifra: nova.dobavljac_sifra || null,
      broj_otpremnice: nova.broj_otpremnice.trim() || null,
      datum: nova.datum || null,
      napomena: nova.napomena.trim() || null,
      fotografije: nova.fotografije,
      stavke,
    }
    if (!telo.dobavljac && !telo.broj_otpremnice && !stavke.length && !nova.fotografije.length) {
      setGreska(t('skl.prazno')); return
    }
    // Ista otpremnica već upisana? (Apross bi drugu odbio, a robu bismo brojali dvaput.)
    const nb = (s) => (s || '').toUpperCase().replace(/[^0-9A-ZČĆŠŽĐ]/g, '')
    const isti = telo.broj_otpremnice && (lista || []).find((p) => nb(p.broj_otpremnice) === nb(telo.broj_otpremnice))
    if (isti) {
      const kad = isti.datum ? isti.datum.split('-').reverse().join('.') + '.' : ''
      const podaci = `${isti.dobavljac || ''} ${kad}${isti.apross_broj ? t('Skladiste.uAprossuBr', { n: isti.apross_broj }) : ''}`
      if (!window.confirm(t('Skladiste.duplaOtpremnica', { broj: telo.broj_otpremnice, podaci }))) return
      telo.dupli = true
    }
    setSpremam(true)
    try {
      const p = await api.kreirajPrimku(telo)
      setNova(null); setPoruka(t('skl.spremljeno')); ucitaj()
      if (iUApross === true && p && p.id) { setUredjujeZa(null); setOtvoriApross(true); setDetalj(p) }
    } catch (err) {
      setGreska(err.message)
    } finally {
      setSpremam(false)
    }
  }

  const obrisi = async (p) => {
    if (!window.confirm(t('skl.potvrdiBrisanje'))) return
    setGreska('')
    try { await api.obrisiPrimku(p.id); setDetalj(null); ucitaj() } catch (err) { setGreska(err.message) }
  }

  const spremiBlob = (blob, naziv) => {
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url; a.download = naziv
    document.body.appendChild(a); a.click(); a.remove()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const izvozJedne = async (p) => {
    setGreska('')
    try {
      const blob = await api.preuzmiPrimkuExcel(p.id)
      spremiBlob(blob, `primka-${(p.broj_otpremnice || p.id)}.xlsx`)
    } catch (err) { setGreska(err.message) }
  }

  // Tablica stavki (s iznosom po retku) — koristi se u pregledu primke.
  // Raspored „za vozilo / skladište" se može urediti i naknadno, u pregledu primke.
  const [uredjujeZa, setUredjujeZa] = useState(null)   // { idx, za } ili null
  const spremiZa = async (pid) => {
    if (!uredjujeZa) return
    setGreska('')
    try {
      const p = await api.urediStavku(pid, uredjujeZa.idx, { za: zaCisto(uredjujeZa.za), sifra: uredjujeZa.sifra ?? '', artikl: uredjujeZa.artikl ?? '' })
      setDetalj(p)
      setLista((l) => (l || []).map((x) => (x.id === p.id ? p : x)))
      setUredjujeZa(null)
      ucitajNarudzbe()
    } catch (err) { setGreska(err.message) }
  }

  // Oznaka „osnovno sredstvo" na stavci (Toni 17.12.2026.): izdaje se u Aprossu, ne traži se na nalogu.
  const postaviOs = async (pid, idx, os) => {
    setGreska('')
    try {
      const p = await api.urediStavku(pid, idx, { os })
      setDetalj(p)
      setLista((l) => (l || []).map((x) => (x.id === p.id ? p : x)))
    } catch (err) { setGreska(err.message) }
  }

  const tablicaStavki = (stavke, pid) => (
    <div style={{ overflowX: 'auto' }}>
    <table className="skl-tablica">
      <thead>
        <tr>
          <th title={t('Skladiste.sifraTitle')}>{t('Skladiste.sifra')}</th>
          <th>{t('skl.artiklKratko')}</th>
          <th className="num">{t('skl.kolicina')}</th>
          <th>{t('skl.jedinica')}</th>
          <th className="num">{t('skl.cijena')}</th>
          <th className="num">{t('skl.iznos')}</th>
          <th title={t('Skladiste.zaGbTitle')}>{t('Skladiste.zaGb')}</th>
        </tr>
      </thead>
      <tbody>
        {stavke.map((s, i) => (
          <Fragment key={i}>
          <tr className={s.os ? 'os-red' : undefined}>
            <td>{s.sifra ?? <span className="meta">—</span>}</td>
            <td>{s.artikl}
              {pid != null && (
                <label className={'os-oznaka' + (s.os ? ' da' : '')}>
                  <input type="checkbox" checked={!!s.os} onChange={(e) => postaviOs(pid, i, e.target.checked)} />
                  {t('Skladiste.osOznaka')}
                </label>
              )}
              {s.os && <div className="meta" style={{ fontSize: 12 }}>{t('Skladiste.osNapomena')}</div>}
            </td>
            <td className="num">{broj(s.kolicina)}</td>
            <td>{s.jedinica}</td>
            <td className="num">{s.cijena != null ? eur(s.cijena) : ''}
              {s.rabat != null && s.cijena_bez_rabata != null && (
                <div className="meta" style={{ fontSize: 11 }}>{t('skl.rabatMeta', { r: broj(s.rabat), c: eur(s.cijena_bez_rabata) })}</div>
              )}</td>
            <td className="num">{redIznos(s) != null ? eur(redIznos(s)) : ''}</td>
            <td style={{ whiteSpace: 'nowrap' }}>
              {zaOpis(s.za) || <span className="meta">—</span>}{' '}
              {nepovezanaNarudzba(s, narudzbe) && (
                <span title={t('Skladiste.imaNarudzbuTitle')} style={{ color: '#b45309', fontWeight: 700 }}>{t('Skladiste.imaNarudzbu')} </span>
              )}
              <button type="button" className="btn sekund mali" style={{ padding: '2px 8px', minHeight: 0 }}
                title={t('Skladiste.urediRaspored')}
                onClick={() => setUredjujeZa(uredjujeZa?.idx === i ? null : { idx: i, sifra: s.sifra ?? '', artikl: s.artikl || '', za: (s.za || []).map((z) => ({ ...z })) })}>✏️</button>
            </td>
          </tr>
          {uredjujeZa?.idx === i && (
            <tr>
              <td colSpan={7}>
                <label style={{ marginTop: 0 }}>{t('skl.artiklKratko')}</label>
                <textarea value={uredjujeZa.artikl ?? ''} rows={2} style={{ width: '100%', boxSizing: 'border-box', marginBottom: 6 }}
                  onChange={(e) => setUredjujeZa({ ...uredjujeZa, artikl: e.target.value })} />
                <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                  <label style={{ margin: 0 }}>{t('Skladiste.sifra')}</label>
                  <input value={uredjujeZa.sifra ?? ''} inputMode="numeric" placeholder={t('Skladiste.sifraPh')} title={t('Skladiste.sifraTitle')}
                    style={{ margin: 0, flex: '0 1 120px', minWidth: 0 }}
                    onChange={(e) => setUredjujeZa({ ...uredjujeZa, sifra: e.target.value.replace(/[^0-9]/g, '') })} />
                </div>
                <RasporedVozila za={uredjujeZa.za} kolicina={s.kolicina} jedinica={s.jedinica} narudzbe={narudzbe} artikl={s.artikl} onChange={(za) => setUredjujeZa({ ...uredjujeZa, za })} />
                <div className="btn-red" style={{ marginTop: 6 }}>
                  <button type="button" className="btn mali" onClick={() => spremiZa(pid)}>{t('common.spremi')}</button>
                  <button type="button" className="btn sekund mali" onClick={() => setUredjujeZa(null)}>{t('common.odustani')}</button>
                </div>
              </td>
            </tr>
          )}
          </Fragment>
        ))}
      </tbody>
      {zbrojStavki(stavke) != null && (
        <tfoot>
          <tr>
            <td colSpan={5} style={{ fontWeight: 700 }}>{t('skl.ukupno')}</td>
            <td className="num" style={{ fontWeight: 700 }}>{eur(zbrojStavki(stavke))}</td>
            <td />
          </tr>
        </tfoot>
      )}
    </table>
    </div>
  )

  if (lista === null) return <Layout naslov={t('skl.primkeTab')}><Spinner /></Layout>

  // --- Pregled jedne primke ---
  if (detalj) {
    const str = (detalj.fotografije && detalj.fotografije.length ? detalj.fotografije : (detalj.foto_putanja ? [detalj.foto_putanja] : []))
    return (
      <Layout naslov={t('skl.primkeTab')} nazad={() => setDetalj(null)}>
        {greska && <div className="greska">{greska}</div>}
        <div className="btn-red">
          <button className="btn sekund" onClick={() => setDetalj(null)}>‹ {t('skl.natrag')}</button>
          <button className="btn sekund" onClick={() => izvozJedne(detalj)}>{t('skl.izvoz')}</button>
        </div>
        <div className="karta" style={{ marginTop: 10 }}>
          <div className="naslov-red">
            <h3>
              {detalj.dobavljac || t('skl.bezDobavljaca')}
              {!detalj.apross_broj && aprossDobavljaci && (
                <button type="button" className="btn sekund mali" style={{ marginLeft: 8, padding: '2px 8px', minHeight: 0 }}
                  title={t('Skladiste.promijeniDobavljaca')} onClick={() => setMijenjaDob(!mijenjaDob)}>✏️</button>
              )}
            </h3>
            {detalj.datum && <span className="meta">{datumHR(detalj.datum)}</span>}
          </div>
          {detalj.dobavljac && !detalj.dobavljac_sifra && aprossDobavljaci && !detalj.apross_broj && (
            <p className="meta" style={{ margin: '0 0 6px', color: 'var(--narancasta, #b45309)' }}>{t('Skladiste.dobNijePovezan')}</p>
          )}
          {mijenjaDob && (
            <div style={{ marginBottom: 8 }}>
              <Trazilica placeholder={t('Skladiste.phTraziDobavljaca')} pocetni={detalj.dobavljac || ''}
                trazi={(q) => api.arossPartneri(q)} opis={(p) => `${p.naziv}${p.mjesto ? ' · ' + p.mjesto : ''}`}
                onPick={spremiDobavljaca} />
            </div>
          )}
          <p className="meta">
            {detalj.broj_otpremnice ? `${t('skl.broj')}: ${detalj.broj_otpremnice}` : ''}
            {detalj.kreirao ? `${detalj.broj_otpremnice ? ' · ' : ''}${detalj.kreirao.ime}` : ''}
          </p>
          {detalj.napomena && <p className="meta">{detalj.napomena}</p>}
          {(detalj.stavke || []).length > 0 && tablicaStavki(detalj.stavke, detalj.id)}
          {str.length > 0 && (
            <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap', marginTop: 8 }}>
              {str.map((f, i) => (
                <a key={i} href={medijUrl(f)} target="_blank" rel="noreferrer" className="meta">
                  📷 {t('skl.stranica')} {i + 1}
                </a>
              ))}
            </div>
          )}
          <div className="btn-red" style={{ marginTop: 10 }}>
            <button className="btn sekund mali" onClick={() => obrisi(detalj)}>{t('skl.obrisi')}</button>
          </div>
        </div>
        <PosaljiUApross key={detalj.id + '-' + (detalj.dobavljac_sifra || '')} primka={detalj} otvoreno={otvoriApross}
          vecPoslana={detalj.broj_otpremnice ? (lista || []).find((p) => p.id !== detalj.id && p.apross_broj
            && (p.broj_otpremnice || '').toUpperCase().replace(/[^0-9A-ZČĆŠŽĐ]/g, '') === detalj.broj_otpremnice.toUpperCase().replace(/[^0-9A-ZČĆŠŽĐ]/g, '')) : null}
          vlasnik={!!korisnik?.ai_poslovodja}
          onPonisteno={() => { setDetalj({ ...detalj, apross_broj: null }); ucitaj() }}
          onPoslano={(erp, nova) => {
            if (nova) { setDetalj(nova); ucitaj(); return }   // storno označen obrađenim
            setDetalj({ ...detalj, apross_broj: erp }); setPoruka(t('Skladiste.poslanoPoruka', { erp })); ucitaj()
            api.primka(detalj.id).then(setDetalj).catch(() => {})   // šifre artikala upisane pri slanju
          }} />
      </Layout>
    )
  }

  // --- Forma (nova primka) ---
  if (nova) {
    return (
      <Layout naslov={t('skl.primkeTab')} nazad={odustani}>
        {greska && <div className="greska">{greska}</div>}
        <div className="karta">
          {/* Stranice otpremnice */}
          <input
            ref={fileRef} type="file" accept="image/*" capture="environment"
            onChange={dodajStranicu} style={{ display: 'none' }}
          />
          {/* Galerija: fotke iz obične kamere su pune rezolucije; može više stranica odjednom */}
          <input
            ref={galRef} type="file" accept="image/*" multiple
            onChange={dodajStranicu} style={{ display: 'none' }}
          />
          <label style={{ marginTop: 0 }}>{t('skl.stranice')} ({nova.fotografije.length})</label>
          <p className="meta" style={{ marginTop: 0 }}>{t('skl.straniceHint')}</p>
          {nova.fotografije.length > 0 && (
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', margin: '6px 0' }}>
              {nova.fotografije.map((f, i) => (
                <div key={i} style={{ position: 'relative' }}>
                  <a href={medijUrl(f)} target="_blank" rel="noreferrer">
                    <img src={medijUrl(f)} alt={`${t('skl.stranica')} ${i + 1}`}
                      style={{ width: 84, height: 112, objectFit: 'cover', borderRadius: 6, border: '1px solid var(--rub, #ccc)' }} />
                  </a>
                  <span style={{ position: 'absolute', bottom: 2, left: 4, fontSize: 11, background: 'rgba(0,0,0,.6)', color: '#fff', padding: '0 5px', borderRadius: 4 }}>{i + 1}</span>
                  <button className="btn sekund mali" onClick={() => makniStranicu(i)} title={t('skl.makniStranicu')}
                    style={{ position: 'absolute', top: -8, right: -8, width: 24, height: 24, padding: 0, borderRadius: '50%' }}>✕</button>
                </div>
              ))}
            </div>
          )}
          <div className="btn-red">
            <button className="btn sekund" onClick={() => fileRef.current && fileRef.current.click()} disabled={dodajem || citam}>
              {dodajem ? t('skl.dodajem') : t('skl.dodajStranicu')}
            </button>
            <button className="btn sekund" onClick={() => galRef.current && galRef.current.click()} disabled={dodajem || citam}>
              {t('Skladiste.izGalerije')}
            </button>
            <button className="btn" onClick={procitaj} disabled={citam || dodajem || !nova.fotografije.length}>
              {citam ? t('skl.citamVise', { n: nova.fotografije.length }) : t('skl.procitaj')}
            </button>
          </div>

          <label>{t('skl.dobavljac')}</label>
          {/* Samo postojeći Apross partner; tipkanjem se traži, odabirom se veže šifra. */}
          <Trazilica key={'dob' + (nova.dobKljuc || 0)} placeholder={t('Skladiste.phTraziDobavljaca')}
            pocetni={nova.dobavljac || nova.dobavljac_procitano || ''}
            trazi={(q) => api.arossPartneri(q)} opis={(p) => `${p.naziv}${p.mjesto ? ' · ' + p.mjesto : ''}`}
            onPick={(p) => setNova((x) => ({ ...x, dobavljac: (p.naziv || '').trim(), dobavljac_sifra: p.sifra }))}
            onTipka={(v) => setNova((x) => ({ ...x, dobavljac: v, dobavljac_sifra: null }))} />
          {nova.dobavljac_sifra
            ? <div className="meta" style={{ marginTop: 4, color: 'var(--zelena, green)' }}>{t('Skladiste.dobavljacOdabran', { naziv: nova.dobavljac, sifra: nova.dobavljac_sifra })}</div>
            : (aprossDobavljaci && (nova.dobavljac_procitano || nova.dobavljac)) && (
              <div className="meta" style={{ marginTop: 4, color: 'var(--narancasta, #b45309)' }}>
                {nova.dobavljac_procitano ? t('Skladiste.dobNijePronadjen', { p: nova.dobavljac_procitano }) : t('Skladiste.dobOdaberiSPopisa')}
              </div>
            )}

          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
            <div style={{ flex: '1 1 140px' }}>
              <label>{t('skl.broj')}</label>
              <input value={nova.broj_otpremnice} onChange={(e) => postaviPolje('broj_otpremnice', e.target.value)} />
            </div>
            <div style={{ flex: '1 1 140px' }}>
              <label>{t('skl.datum')}</label>
              <input type="date" value={nova.datum || ''} onChange={(e) => postaviPolje('datum', e.target.value)} />
            </div>
          </div>

          <label>{t('skl.narucioZadano')}</label>
          <select value={nova.narucio_id || ''} onChange={(e) => postaviPolje('narucio_id', e.target.value)}>
            <option value="">—</option>
            {narucitelji.map((n) => <option key={n.id} value={n.id}>{n.ime}</option>)}
          </select>

          {spajanje && spajanje.length > 0 && (
            <div className="sp-panel">
              <h4>{t('Skladiste.spNaslov', { n: spajanje.length })}</h4>
              <p className="meta" style={{ margin: '0 0 6px' }}>{t('Skladiste.spOpis')}</p>
              {spajanje.map((x, j) => (
                <label key={j} className="sp-red">
                  <input type="checkbox" checked={x.da} onChange={(e) => setSpajanje((l) => l.map((y, k) => (k === j ? { ...y, da: e.target.checked } : y)))} />
                  <span>
                    <b>{nova.stavke[x.idx]?.artikl || '—'}</b>
                    <span className="sp-strelica"> → </span>
                    {x.skladiste ? `📦 ${t('Skladiste.skladiste')}` : <b>GB {x.gb || '—'}</b>} · {x.naziv}
                    <span className="meta"> · {broj(x.kolicina)} {t('Skladiste.spOd')} {broj(x.naruceno_kolicina)}{x.dobavljac ? ` · ${x.dobavljac}` : ''} · {x.razlog}</span>
                  </span>
                </label>
              ))}
              <div className="btn-red" style={{ marginTop: 6 }}>
                <button type="button" className="btn" onClick={potvrdiSpajanje}>{t('Skladiste.spPotvrdi')}</button>
                <button type="button" className="btn sekund" onClick={() => setSpajanje(null)}>{t('Skladiste.spNe')}</button>
              </div>
            </div>
          )}

          {nadjeno > 0 && (
            <div className="sp-nadjeno">
              <b>🛒 {t('Skladiste.spNadjeno', { n: nadjeno, m: nova.stavke.length })}</b>
              <span>{t('Skladiste.spNadjenoOpis')}</span>
            </div>
          )}
          <label>{t('skl.stavke')} ({nova.stavke.length})</label>
          {nova.stavke.map((s, i) => (
            <div key={i} className="karta" style={{ padding: 8, marginTop: 6 }}>
              <div style={{ display: 'flex', gap: 6 }}>
                <input placeholder={t('Skladiste.sifraPh')} title={t('Skladiste.sifraTitle')} value={s.sifra ?? ''} inputMode="numeric"
                  style={{ flex: '0 0 84px', minWidth: 0, margin: 0 }}
                  onChange={(e) => postaviStavku(i, 'sifra', e.target.value.replace(/[^0-9]/g, ''))} />
                <input placeholder={t('skl.artikl')} value={s.artikl} style={{ flex: 1, minWidth: 0, margin: 0 }}
                  onChange={(e) => postaviStavku(i, 'artikl', e.target.value)} />
              </div>
              <div style={{ display: 'flex', gap: 6, marginTop: 6, alignItems: 'flex-end' }}>
                <div style={{ flex: '1 1 70px' }}>
                  <label style={{ marginTop: 0 }}>{t('skl.kolicina')}</label>
                  <input type="number" step="any" value={s.kolicina}
                    onChange={(e) => postaviStavku(i, 'kolicina', e.target.value)} />
                </div>
                <div style={{ flex: '1 1 60px' }}>
                  <label style={{ marginTop: 0 }}>{t('skl.jedinica')}</label>
                  <input value={s.jedinica} onChange={(e) => postaviStavku(i, 'jedinica', e.target.value)} />
                </div>
                <div style={{ flex: '1 1 80px' }}>
                  <label style={{ marginTop: 0 }}>{t('skl.cijena')}</label>
                  <input type="number" step="any" value={s.cijena}
                    onChange={(e) => postaviStavku(i, 'cijena', e.target.value)} />
                </div>
                <div style={{ flex: '1 1 56px' }}>
                  <label style={{ marginTop: 0 }}>{t('skl.rabat')}</label>
                  <input type="number" step="any" min="0" max="99" inputMode="decimal" value={s.rabat ?? ''}
                    onChange={(e) => postaviStavku(i, 'rabat', e.target.value)} />
                </div>
                <button className="btn sekund mali" onClick={() => makniStavku(i)} title={t('skl.makni')}>✕</button>
              </div>
              <label className={'os-oznaka' + (s.os ? ' da' : '')} style={{ margin: '8px 0 2px' }}>
                <input type="checkbox" checked={!!s.os} onChange={(e) => postaviStavku(i, 'os', e.target.checked)} />
                {t('Skladiste.osOznaka')}
              </label>
              {s.os && <div className="meta" style={{ fontSize: 12 }}>{t('Skladiste.osNapomena')}</div>}
              <RasporedVozila za={s.za || []} kolicina={s.kolicina} jedinica={s.jedinica} narudzbe={narudzbe} artikl={s.artikl} onChange={(za) => postaviZa(i, za)} />
              {redIznos(s) != null && (
                <p className="meta" style={{ textAlign: 'right', margin: '4px 2px 0' }}>{t('skl.iznos')}: {eur(redIznos(s))}</p>
              )}
            </div>
          ))}
          <button className="btn sekund mali" style={{ marginTop: 6 }} onClick={dodajStavku}>{t('skl.dodajStavku')}</button>
          {zbrojStavki(nova.stavke) != null && (
            <p style={{ textAlign: 'right', marginTop: 8, fontWeight: 700 }}>
              {t('skl.ukupno')}: {eur(zbrojStavki(nova.stavke))}
            </p>
          )}

          <label style={{ marginTop: 10 }}>{t('skl.napomena')}</label>
          <textarea value={nova.napomena} onChange={(e) => postaviPolje('napomena', e.target.value)} />

          {/* Nakon učitavanja (ima stavki): spremi i odmah na slanje u Apross */}
          {nova.stavke.some((s) => (s.artikl || '').trim()) && (
            <button className="btn" style={{ marginTop: 10, width: '100%' }} onClick={() => spremi(true)} disabled={spremam || citam || dodajem}>
              {spremam ? t('skl.spremam') : t('Skladiste.spremiIPosalji')}
            </button>
          )}
          <div className="btn-red" style={{ marginTop: 10 }}>
            <button className="btn" onClick={() => spremi(false)} disabled={spremam || citam || dodajem}>
              {spremam ? t('skl.spremam') : t('skl.spremi')}
            </button>
            <button className="btn sekund" onClick={odustani} disabled={spremam}>{t('skl.odustani')}</button>
          </div>
        </div>
      </Layout>
    )
  }

  // --- Popis primki (kompaktno) ---
  const qn = norm(q.trim())
  // traži i po GB-u za koje je vozilo dio naručen
  const matchArtikli = (p) => (qn ? (p.stavke || []).filter((s) => norm(s.artikl).includes(qn) || String(s.sifra ?? '') === qn
    || (s.za || []).some((z) => norm(z.gb) === qn)) : [])
  // Broj otpremnice uspoređuj bez razmaka/crtica/točaka — isto kao backend kad javi
  // „otpremnica je već upisana" (inače „6409-03-261" ne nađe spremljeni „6409 03 261").
  const qBroj = qn.replace(/[^a-z0-9]/g, '')
  // Apross broj primke (ERP broj koji Apross vrati pri slanju): točan pogodak ide na vrh popisa
  // (pretraga „2745" nađe primku #2745, a ne otpremnicu „2745-01-261").
  const jeAprossBroj = (p) => !!qn && p.apross_broj != null && String(p.apross_broj) === qn
  const odgovara = (p) => !qn
    || jeAprossBroj(p)
    || norm(p.dobavljac).includes(qn)
    || norm(p.broj_otpremnice).includes(qn)
    || (qBroj.length >= 3 && norm(p.broj_otpremnice).replace(/[^a-z0-9]/g, '').includes(qBroj))
    || matchArtikli(p).length > 0
  const prikaz = lista.filter(odgovara).sort((a, b) => Number(jeAprossBroj(b)) - Number(jeAprossBroj(a)))

  return (
    <Layout naslov={t('skl.primkeTab')}>
      {greska && <div className="greska">{greska}</div>}
      {poruka && <div className="uspjeh">{poruka}</div>}

      <button className="btn" onClick={zapocni}>{t('skl.nova')}</button>

      {lista.length > 0 && (
        <input style={{ marginTop: 10 }} value={q}
          onChange={(e) => setQ(e.target.value)} placeholder={t('skl.trazi')} />
      )}

      <div style={{ marginTop: 14 }}>
        {lista.length === 0 ? (
          <p className="meta">{t('skl.nema')}</p>
        ) : prikaz.length === 0 ? (
          <p className="meta">{t('skl.nemaRezultata', { q: q.trim() })}</p>
        ) : prikaz.map((p) => {
          const str = (p.fotografije && p.fotografije.length ? p.fotografije : (p.foto_putanja ? [p.foto_putanja] : []))
          const uk = zbrojStavki(p.stavke)
          const mArt = matchArtikli(p)
          return (
            <div key={p.id} className="karta skl-red" onClick={() => { setPoruka(''); setUredjujeZa(null); setOtvoriApross(false); otvoriDetalj(p) }}
              style={{ cursor: 'pointer', ...(istaknuta === p.id ? { outline: '2px solid var(--plava, #2563eb)', transition: 'outline .3s' } : {}) }}>
              <div className="naslov-red">
                <h3>{p.dobavljac || t('skl.bezDobavljaca')}</h3>
                <span className="meta">{datumHR(p.datum)} ›</span>
              </div>
              <p className="meta" style={{ marginBottom: 0 }}>
                {p.broj_otpremnice ? `${t('skl.broj')}: ${p.broj_otpremnice} · ` : ''}
                {p.apross_broj ? `${t('skl.aprossBr', { n: p.apross_broj })} · ` : ''}
                {t('skl.stavkiBr', { n: (p.stavke || []).length })}
                {str.length ? ` · ${t('skl.brStranica', { n: str.length })}` : ''}
                {uk != null ? ` · ${eur(uk)}` : ''}
              </p>
              {mArt.length > 0 && (
                <p className="meta" style={{ marginTop: 4, color: 'var(--plava, #2563eb)' }}>
                  🔎 {mArt.slice(0, 3).map((s) => (s.sifra ? s.sifra + ' · ' : '') + s.artikl + ((s.za || []).length ? ` (${zaOpis(s.za)})` : '')).join(' · ')}{mArt.length > 3 ? ` +${mArt.length - 3}` : ''}
                </p>
              )}
            </div>
          )
        })}
      </div>
    </Layout>
  )
}
