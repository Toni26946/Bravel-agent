import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { useAuth } from '../auth'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { hrDatum } from '../pregledi'
import { MobFilteri, useMobitel } from '../mobilno'

// 📦⏳ „Ušlo, nije izašlo" (Toni 09.12.2026.): dijelovi zaprimljeni primkom koji još nisu
// izdani na radni nalog — koliko dana stoje, dobavljač, primka, iznos. Skladištar i voditelji.
// Kad je primka u Aprossu, „nije izdano" = stanje u Aprossu (vidi backend app/neizdano.py).

const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
const FILTRI = [0, 7, 30]
// Redoslijed popisa (Veljko 13.12.2026., #756): po danima, iznosu/cijeni, artiklu ili dobavljaču
const usp = (a, b) => String(a || '').localeCompare(String(b || ''), 'hr', { sensitivity: 'base' })
const RASPORED = {
  dani_sil: (a, b) => b.dani - a.dani,
  dani_ras: (a, b) => a.dani - b.dani,
  iznos_sil: (a, b) => (b.iznos ?? -Infinity) - (a.iznos ?? -Infinity),
  iznos_ras: (a, b) => (a.iznos ?? Infinity) - (b.iznos ?? Infinity),
  cijena_sil: (a, b) => (b.cijena ?? -Infinity) - (a.cijena ?? -Infinity),
  cijena_ras: (a, b) => (a.cijena ?? Infinity) - (b.cijena ?? Infinity),
  artikl: (a, b) => usp(a.artikl, b.artikl),
  dobavljac: (a, b) => usp(a.dobavljac, b.dobavljac) || b.dani - a.dani,
  datum_nov: (a, b) => usp(b.datum, a.datum),
}
// Jedinična cijena = iznos ÷ količina koja nije izdana (kad je iznos poznat)
const sCijenom = (r) => ({ ...r, cijena: r.iznos != null && r.neizdano ? r.iznos / r.neizdano : null })

export default function SkladisteNeizdano() {
  const { t } = useT()
  const mob = useMobitel()
  const [dani, setDani] = useState(7)
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [q, setQ] = useState('')
  const [redoslijed, setRedoslijed] = useState('dani_sil')
  const [dob, setDob] = useState('')
  const [osoba, setOsoba] = useState('')   // filtar po tome tko je upisao primku (Toni 14.12.2026.)
  const { korisnik } = useAuth()
  const [bezRucno, setBezIzuzetih] = useState(null)   // bez primki osoba čije se primke ne uzimaju u obzir (Toni 17.12.2026.)
  // (zadano uključeno; osobi čije su to primke zadano ISKLJUČENO — ona radi baš s tim stavkama)
  // Osnovno sredstvo (Toni 18.12.2026.): gumb → OBAVEZAN izbor GB-a → stavka prelazi na popis
  // „Za osnovno sredstvo" na vrhu, grupiran po GB-u. Popis je UVIJEK vidljiv (neovisno o filtrima —
  // označena stavka s izuzete primke prije je nestala bez traga). Ništa se samo ne šalje u Apross.
  const [prikaziOs, setPrikaziOs] = useState(true)
  const [zadnjiOs, setZadnjiOs] = useState(null)   // zadnja upravo označena stavka (za „Poništi")
  const [osObr, setOsObr] = useState(null)         // { kljuc, gb, greska } — otvoren upis GB-a
  // Razduži izravno s popisa (Toni 17.12.2026.): GB + količina + tip. Na otvoren nalog tog GB-a;
  // bez otvorenog naloga (i za primke koje se vode zasebno) → izdatnica bez naloga, čeka slanje.
  const [razd, setRazd] = useState(null)             // { kljuc, gb, kol, tip } — otvoren obrazac
  const [razduzeno, setRazduzeno] = useState(null)   // { artikl, gb, bez } — zadnje razduženje
  const [osGb, setOsGb] = useState('')               // zadani GB za osnovno sredstvo (radiona)
  useEffect(() => {
    api.neizdano(0).then(setData).catch((e) => setGreska(e.message))
    api.izdatniceBezNaloga().then((d) => setOsGb(d?.os_gb || '')).catch(() => {})
  }, [])

  const kljuc = (r) => `${r.primka_id}-${r.idx}`
  const razduzi = async (r) => {
    const tip = razd?.tip === 'osnovno' ? 'osnovno' : 'dijelovi'
    const gb = (razd?.gb || '').trim() || (tip === 'osnovno' ? osGb : '')
    const kol = parseFloat(String(razd?.kol || '').replace(',', '.'))
    if (!gb || !kol) { setGreska(t('Neizdano.unesiGbKol')); return }
    setGreska('')
    try {
      const p = await api.dodajRazduzenje(r.primka_id, r.idx, { gb, kolicina: kol, tip })
      const zadnje = (p?.stavke?.[r.idx]?.razduzenja || []).slice(-1)[0]
      setRazduzeno({ artikl: r.artikl, gb: zadnje?.gb || gb, bez: !!zadnje?.bez_naloga })
      setRazd(null)
      setData(await api.neizdano(0))
    } catch (e) { setGreska(e.message) }
  }
  const postaviOs = async (r, os, gb = null) => {
    setGreska('')
    let p
    try {
      p = await api.urediStavku(r.primka_id, r.idx, os ? { os: true, os_gb: gb } : { os: false })
    } catch (e) {
      if (osObr) setOsObr((o) => (o ? { ...o, greska: e.message } : o))   // npr. nepoznat GB — obrazac ostaje otvoren
      else setGreska(e.message)
      return
    }
    const gbN = os ? (p?.stavke?.[r.idx]?.os_gb || gb) : null
    setOsObr(null)
    setData((d) => {
      const bez = (l) => (l || []).filter((x) => kljuc(x) !== kljuc(r))
      return os ? { ...d, redovi: bez(d.redovi), os_redovi: [...bez(d.os_redovi), { ...r, os: true, os_gb: gbN }] }
        : { ...d, os_redovi: bez(d.os_redovi), redovi: [...bez(d.redovi), { ...r, os: false, os_gb: null }] }
    })
    setZadnjiOs(os ? { ...r, os_gb: gbN } : null)
    if (os) setPrikaziOs(true)
    setRazduzeno(null)
  }
  const spremiOs = (r) => {
    const gb = (osObr?.gb || '').trim()
    if (!gb) { setOsObr((o) => ({ ...o, greska: t('Neizdano.osUnesiGb') })); return }
    postaviOs(r, true, gb)
  }
  // Upis GB-a za osnovno sredstvo (isti obrazac u popisu i u „Za osnovno sredstvo").
  const osForma = (r) => (
    <div className="nz-razd nz-osgb">
      <span style={{ fontWeight: 600 }}>🏷 {t('Neizdano.osZaGb')}</span>
      <input value={osObr.gb} placeholder="GB" maxLength={20} autoFocus style={{ width: 80 }} aria-label="GB"
        onChange={(e) => setOsObr((o) => ({ ...o, gb: e.target.value.toUpperCase(), greska: '' }))}
        onKeyDown={(e) => { if (e.key === 'Enter') spremiOs(r) }} />
      <button className="btn mali" onClick={() => spremiOs(r)}>{t('Neizdano.osSpremi')}</button>
      <button className="btn sekund mali" onClick={() => setOsObr(null)} title={t('Neizdano.odustani')} aria-label={t('Neizdano.odustani')}>✕</button>
      {osObr.greska && <span className="nz-osgb-greska" style={{ flexBasis: '100%', color: '#b91c1c', fontWeight: 600 }}>{osObr.greska}</span>}
    </div>
  )
  // Radnje uz stavku (isto na računalu i mobitelu): Razduži + Osnovno sredstvo.
  const mali = { padding: '2px 10px', minHeight: 0, fontSize: 12, whiteSpace: 'nowrap' }
  const radnje = (r, mobitel) => {
    const otvoren = razd?.kljuc === kljuc(r)
    const osOtv = osObr?.kljuc === kljuc(r)
    const stil = mobitel ? undefined : mali
    return (
      <div style={{ marginTop: mobitel ? 6 : 4, display: 'flex', gap: mobitel ? 8 : 6, alignItems: 'center', flexWrap: 'wrap' }}>
        {!otvoren && !osOtv && (
          <button className="btn mali" style={stil}
            onClick={() => { setGreska(''); setOsObr(null); setRazd({ kljuc: kljuc(r), gb: (r.za_gb || [])[0] || '', kol: String(r.neizdano ?? ''), tip: 'dijelovi' }) }}>
            📤 {t('Neizdano.razduzi')}
          </button>
        )}
        {!otvoren && !osOtv && (
          <button className="btn sekund mali" style={stil} title={t('Neizdano.osTitle')}
            onClick={() => { setGreska(''); setRazd(null); setOsObr({ kljuc: kljuc(r), gb: (r.za_gb || [])[0] || '', greska: '' }) }}>
            🏷 {t('Neizdano.osGumb')}
          </button>
        )}
        {osOtv && osForma(r)}
        {otvoren && (
          <div className="nz-razd">
            <input value={razd.gb} placeholder={(razd.tip === 'osnovno' && osGb) || 'GB'} maxLength={20} autoFocus style={{ width: 70 }}
              onChange={(e) => setRazd((p) => ({ ...p, gb: e.target.value.toUpperCase() }))} />
            <input value={razd.kol} type="text" inputMode="decimal" style={{ width: 60 }} aria-label={t('Neizdano.kolicina')}
              onChange={(e) => setRazd((p) => ({ ...p, kol: e.target.value.replace(/[^0-9.,]/g, '') }))}
              onKeyDown={(e) => { if (e.key === 'Enter') razduzi(r) }} />
            <select className={razd.tip === 'osnovno' ? 'sdr-tip os' : 'sdr-tip'} value={razd.tip}
              onChange={(e) => setRazd((p) => ({ ...p, tip: e.target.value }))}>
              <option value="dijelovi">{t('Neizdano.tipDijelovi')}</option>
              <option value="osnovno">{t('Neizdano.tipOsnovno')}</option>
            </select>
            <button className="btn mali" onClick={() => razduzi(r)}>{t('Neizdano.razduzi')}</button>
            <button className="btn sekund mali" onClick={() => setRazd(null)} title={t('Neizdano.odustani')}>✕</button>
          </div>
        )}
      </div>
    )
  }
  const sviRedovi = data?.redovi || []
  const izuzeti = [...new Set(sviRedovi.filter((r) => r.izuzeta).map((r) => r.upisao).filter(Boolean))]
  const bezIzuzetih = bezRucno ?? !izuzeti.includes(korisnik?.ime)
  // Osnovna sredstva: SVA, bez ijednog filtra (ni „bez primki", ni dani, ni dobavljač).
  const osRedovi = (data?.os_redovi || []).map(sCijenom).sort(RASPORED.datum_nov)
  // Grupe po GB-u; stavke kojima GB još nije upisan su prve (traže „Dodaj GB").
  const osGrupe = Object.entries(osRedovi.reduce((m, r) => { const g = r.os_gb || ''; (m[g] = m[g] || []).push(r); return m }, {}))
    .sort((a, b) => (a[0] === '' ? -1 : b[0] === '' ? 1 : a[0].localeCompare(b[0], 'hr', { numeric: true })))
  const svi = bezIzuzetih ? sviRedovi.filter((r) => !r.izuzeta) : sviRedovi
  const qn = norm(q.trim())
  const vidljivi = svi
    .filter((r) => !dani || r.dani > dani)
    .filter((r) => !dob || (r.dobavljac || '') === dob)
    .filter((r) => !osoba || (r.upisao || '') === osoba)
    .filter((r) => !qn || norm([r.artikl, r.sifra, r.dobavljac, r.broj_otpremnice, r.apross_primka, r.upisao, ...(r.za_gb || [])].join(' ')).includes(qn))
    .map(sCijenom)
    .sort(RASPORED[redoslijed] || RASPORED.dani_sil)
  // Dobavljači za padajući izbornik: broj stavki unutar odabranog razdoblja (dani)
  const dobavljaci = Object.entries(svi.filter((r) => !dani || r.dani > dani)
    .reduce((m, r) => { const k = r.dobavljac || ''; m[k] = (m[k] || 0) + 1; return m }, {}))
    .sort((a, b) => usp(a[0], b[0]))
  const osobe = Object.entries(svi.filter((r) => !dani || r.dani > dani)
    .reduce((m, r) => { const k = r.upisao || ''; m[k] = (m[k] || 0) + 1; return m }, {}))
    .sort((a, b) => usp(a[0], b[0]))
  // Osnovna sredstva se ne broje u zbroj (nisu u popisu).
  const brojStavki = vidljivi.length
  const iznos = vidljivi.reduce((s, r) => s + (r.iznos || 0), 0)
  const brojZa = (g) => svi.filter((r) => !g || r.dani > g).length

  return (
    <Layout naslov={t('Neizdano.naslov')}>
      {greska && <div className="greska">{greska}</div>}
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('Neizdano.opis')}</p>
      {data && !data.apross && <p className="meta" style={{ color: '#b45309' }}>{t('Neizdano.bezAprossa')}</p>}
      <MobFilteri aktivno={dani !== 7 || !!dob || !!osoba || redoslijed !== 'dani_sil' || (izuzeti.length > 0 && !bezIzuzetih)}
        sazetak={[dani ? t('Neizdano.starije', { d: dani, n: brojZa(dani) }) : t('Neizdano.sve', { n: brojZa(0) }), dob, osoba].filter(Boolean).join(' · ')}>
      <div className="btn-red" style={{ flexWrap: 'wrap', marginBottom: 8 }}>
        {FILTRI.map((g) => (
          <button key={g} className={'btn mali' + (dani === g ? '' : ' sekund')} onClick={() => setDani(g)}>
            {g ? t('Neizdano.starije', { d: g, n: brojZa(g) }) : t('Neizdano.sve', { n: brojZa(0) })}
          </button>
        ))}
      </div>
      <div className="btn-red" style={{ flexWrap: 'wrap', gap: 8, marginBottom: 8 }}>
        <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 220px' }}>
          {t('Neizdano.poredaj')}
          <select value={redoslijed} onChange={(e) => setRedoslijed(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
            {Object.keys(RASPORED).map((k) => <option key={k} value={k}>{t('Neizdano.r_' + k)}</option>)}
          </select>
        </label>
        <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 220px' }}>
          {t('Neizdano.dobavljac')}:
          <select value={dob} onChange={(e) => setDob(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
            <option value="">{t('Neizdano.sviDobavljaci')}</option>
            {dob && !dobavljaci.some(([d]) => d === dob) && <option value={dob}>{dob} (0)</option>}
            {dobavljaci.filter(([d]) => d).map(([d, n]) => <option key={d} value={d}>{d} ({n})</option>)}
          </select>
        </label>
        <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 220px' }}>
          {t('Neizdano.upisao')}:
          <select value={osoba} onChange={(e) => setOsoba(e.target.value)} style={{ flex: 1, minWidth: 0 }}>
            <option value="">{t('Neizdano.sveOsobe')}</option>
            {osoba && !osobe.some(([o]) => o === osoba) && <option value={osoba}>{osoba} (0)</option>}
            {osobe.filter(([o]) => o).map(([o, n]) => <option key={o} value={o}>{o} ({n})</option>)}
          </select>
        </label>
        {izuzeti.length > 0 && (
          <label className="pos-toggle meta" style={{ flex: '1 1 220px' }}>
            <input type="checkbox" checked={bezIzuzetih} onChange={(e) => setBezIzuzetih(e.target.checked)} />
            {t('Neizdano.bezPrimki', { tko: izuzeti.join(', ') })}
          </label>
        )}
      </div>
      </MobFilteri>
      {zadnjiOs && (
        <div className="karta nz-os-poruka" role="status" style={{ padding: '8px 12px', margin: '0 0 8px', display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', background: '#fff7e6', border: '1px solid #f5c26b' }}>
          <span style={{ flex: '1 1 220px', minWidth: 0 }}>🏷 {t('Neizdano.osOznaceno', { artikl: zadnjiOs.artikl || '', gb: zadnjiOs.os_gb || '—' })}</span>
          <button className="btn sekund mali" onClick={() => postaviOs(zadnjiOs, false)}>↩ {t('Neizdano.osPonisti')}</button>
          <button className="btn sekund mali" onClick={() => setZadnjiOs(null)} title={t('Neizdano.osZatvori')} aria-label={t('Neizdano.osZatvori')}>✕</button>
        </div>
      )}
      {osRedovi.length > 0 && (
        <div className="karta nz-os" style={{ padding: '8px 12px', margin: '0 0 8px', background: '#f1f3f7' }}>
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
            <b style={{ flex: '1 1 200px', minWidth: 0 }}>🏷 {t('Neizdano.osNaslov', { n: osRedovi.length })}</b>
            <button className="btn sekund mali" onClick={() => setPrikaziOs((v) => !v)}>
              {prikaziOs ? t('Neizdano.osSakrij') : t('Neizdano.osPrikazi')}
            </button>
          </div>
          {prikaziOs && (
            <>
              <p className="meta" style={{ margin: '6px 0 4px' }}>{t('Neizdano.osOpis')}</p>
              {osGrupe.map(([gb, lista]) => (
                <div key={gb || '-'} className="nz-os-grupa" style={{ borderTop: '1px solid #d9dee8', padding: '8px 0 2px' }}>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
                    <b style={{ fontSize: 16, color: gb ? undefined : '#b45309' }}>{gb ? `GB ${gb}` : `⚠ ${t('Neizdano.osBezGb')}`}</b>
                    <span className="meta">({lista.length}) · {eur(lista.reduce((z, r) => z + (r.iznos || 0), 0))}</span>
                  </div>
                  {lista.map((r) => (
                    <div key={kljuc(r)} className="nz-os-red" style={{ display: 'flex', gap: 8, alignItems: 'center', flexWrap: 'wrap', padding: '6px 0 6px 10px' }}>
                      <div style={{ flex: '1 1 240px', minWidth: 0 }}>
                        <div style={{ fontWeight: 600 }}>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}</div>
                        <div className="meta">
                          {broj(r.neizdano)} {r.jedinica}{r.iznos != null ? <> · <b style={{ color: 'var(--tekst)' }}>{eur(r.iznos)}</b></> : ''}
                          {' · '}{r.dobavljac || '—'}
                        </div>
                        <div className="meta">
                          <Link to={`/skladiste/primke?primka=${r.primka_id}`} style={{ color: 'var(--plava)', fontWeight: 600 }}>📥 {r.broj_otpremnice || `#${r.primka_id}`}</Link>
                          {' · '}{hrDatum(r.datum)}{r.apross_primka ? ` · Apross #${r.apross_primka}` : ''}
                          {r.upisao ? ` · ${t('Neizdano.upisao')}: ${r.upisao}` : ''}
                        </div>
                      </div>
                      {osObr?.kljuc === kljuc(r) ? osForma(r) : (
                        <>
                          <button className={r.os_gb ? 'btn sekund mali' : 'btn mali'}
                            onClick={() => { setGreska(''); setRazd(null); setOsObr({ kljuc: kljuc(r), gb: r.os_gb || '', greska: '' }) }}>
                            {r.os_gb ? t('Neizdano.osPromijeniGb') : `➕ ${t('Neizdano.osDodajGb')}`}
                          </button>
                          <button className="btn sekund mali" onClick={() => postaviOs(r, false)}>↩ {t('Neizdano.osPonisti')}</button>
                        </>
                      )}
                    </div>
                  ))}
                </div>
              ))}
            </>
          )}
        </div>
      )}
      {razduzeno && (
        <div className="karta" style={{ padding: '8px 12px', margin: '0 0 8px', display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap', background: '#f4f8ff' }}>
          <span style={{ flex: '1 1 200px', minWidth: 0 }}>
            📤 {t(razduzeno.bez ? 'Neizdano.razduzenoBez' : 'Neizdano.razduzenoNalog', { artikl: razduzeno.artikl || '', gb: razduzeno.gb })}
          </span>
          {razduzeno.bez && <Link className="btn sekund mali" to="/skladiste/izdatnice?bez=1">{t('Neizdano.otvoriIzdatnice')}</Link>}
        </div>
      )}
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Neizdano.trazi')} style={{ marginBottom: 6 }} />
      {data === null ? (greska ? null : <Spinner />) : vidljivi.length === 0 ? <p className="meta">{t('Neizdano.nema')}</p> : (
        <>
          <p style={{ margin: '4px 0 6px' }}>{t('Neizdano.ukupno', { n: brojStavki })} <b>{eur(iznos)}</b></p>
          {mob ? (
            // Mobitel: kartica po stavci umjesto široke tablice (bez vodoravnog pomicanja)
            <div className="nz-kartice">
              {vidljivi.map((r) => (
                <div key={`${r.primka_id}-${r.idx}`} className="karta" style={{ padding: '10px 12px', marginBottom: 8,  }}>
                  <div style={{ display: 'flex', gap: 10, alignItems: 'baseline' }}>
                    <b style={{ fontSize: 18, minWidth: 34, color: r.dani > 30 ? '#b91c1c' : r.dani > 7 ? '#b45309' : undefined }}>{r.dani}d</b>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 600 }}>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}</div>
                      <div className="meta">
                        {broj(r.neizdano)} {r.jedinica}{r.neizdano !== r.primljeno ? ` / ${broj(r.primljeno)}` : ''}
                        {r.iznos != null ? <> · <b style={{ color: 'var(--tekst)' }}>{eur(r.iznos)}</b></> : ''}
                      </div>
                      <div className="meta">{r.dobavljac || '—'}</div>
                      <div className="meta">
                        <Link to={`/skladiste/primke?primka=${r.primka_id}`} style={{ color: 'var(--plava)', fontWeight: 600 }}>📥 {r.broj_otpremnice || `#${r.primka_id}`}</Link>
                        {' · '}{hrDatum(r.datum)}{r.apross_primka ? ` · Apross #${r.apross_primka}` : ''}
                        {r.upisao ? ` · ${t('Neizdano.upisao')}: ${r.upisao}` : ''}
                        {((r.za_gb || []).length > 0 || r.skladiste) ? ` · ${[...(r.za_gb || []).map((g) => `GB ${g}`), r.skladiste ? t('Neizdano.skladiste') : ''].filter(Boolean).join(', ')}` : ''}
                      </div>
                      {radnje(r, true)}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          ) : (
          <div style={{ overflowX: 'auto' }}>
            <table className="skl-tablica">
              <thead>
                <tr>
                  <th className="num">{t('Neizdano.dana')}</th>
                  <th>{t('Neizdano.artikl')}</th>
                  <th className="num">{t('Neizdano.nijeIzdano')}</th>
                  <th className="num">{t('Neizdano.iznos')}</th>
                  <th>{t('Neizdano.dobavljac')}</th>
                  <th>{t('Neizdano.primka')}</th>
                  <th>{t('Neizdano.upisao')}</th>
                  <th>{t('Neizdano.za')}</th>
                </tr>
              </thead>
              <tbody>
                {vidljivi.map((r) => (
                  <tr key={`${r.primka_id}-${r.idx}`}>
                    <td className="num" style={{ fontWeight: 700, color: r.dani > 30 ? '#b91c1c' : r.dani > 7 ? '#b45309' : undefined }}>{r.dani}</td>
                    <td>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}
                      {/* Gumbi su ispod naziva (ne u novom stupcu) da tablica ne postane šira od ekrana. */}
                      {radnje(r, false)}
                    </td>
                    <td className="num" style={{ whiteSpace: 'nowrap' }}>
                      {broj(r.neizdano)} {r.jedinica}
                      {r.neizdano !== r.primljeno && <span className="meta"> / {broj(r.primljeno)}</span>}
                    </td>
                    <td className="num" style={{ whiteSpace: 'nowrap' }}>{eur(r.iznos)}</td>
                    <td>{r.dobavljac || '—'}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      <Link to={`/skladiste/primke?primka=${r.primka_id}`}>{r.broj_otpremnice || `#${r.primka_id}`}</Link>
                      <span className="meta"> · {hrDatum(r.datum)}{r.apross_primka ? ` · Apross #${r.apross_primka}` : ''}</span>
                    </td>
                    <td style={{ whiteSpace: 'nowrap' }}>{r.upisao || '—'}</td>
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {[...(r.za_gb || []).map((g) => `GB ${g}`), r.skladiste ? t('Neizdano.skladiste') : ''].filter(Boolean).join(', ') || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          )}
        </>
      )}
    </Layout>
  )
}
