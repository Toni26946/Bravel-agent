import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { useAuth } from '../auth'
import { MobFilteri, useMobitel } from '../mobilno'

// 🧾 Skladište → Evidencija artikala (Toni 17.12.2026.): svaki dio upisan na radni nalog u obliku
// evidencije iz Aprossa (GB · radnik · artikl · vrijeme · vanjski · količina · vrijednost, red Ukupno
// gore) + status (rezervirano / izdano u Aprossu / zapelo), filtri, „Razduži sada" po retku i Excel.
// Druga kartica: po artiklu — stanje (Apross), rezervirano, raspoloživo. Backend: routers/evidencija_artikala.py.

const eur = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { maximumFractionDigits: 3 }))
const dva = (n) => String(n).padStart(2, '0')
const datum = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return `${dva(d.getDate())}.${dva(d.getMonth() + 1)}.${d.getFullYear()}.`
}
const sat = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return `${dva(d.getHours())}:${dva(d.getMinutes())}`
}
const BOJA = { rezervirano: '#b45309', izdano: '#047857', zapelo: '#b91c1c' }
const POZADINA = { rezervirano: '#fef3c7', izdano: '#d1fae5', zapelo: '#fee2e2' }
const KORAK = 300   // koliko redaka odjednom (ostatak na „Prikaži još")

function spremiBlob(blob, naziv) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = naziv
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

function Cip({ akt, onClick, children }) {
  return <button className={'btn mali' + (akt ? '' : ' sekund')} onClick={onClick} style={{ whiteSpace: 'nowrap' }}>{children}</button>
}

function Status({ r }) {
  const { t } = useT()
  const razlog = r.razlog === 'zatvoren' ? t('EvArt.razlogZatvoren') : r.razlog
  return (
    <span>
      <span style={{ display: 'inline-block', padding: '2px 8px', borderRadius: 999, fontWeight: 700, fontSize: 12, whiteSpace: 'nowrap', color: BOJA[r.status], background: POZADINA[r.status] }}>
        {r.status === 'izdano' ? `✓ Apross #${r.apross_broj}` : r.status === 'zapelo' ? `✗ ${t('EvArt.zapelo')}` : `⏳ ${t('EvArt.rezervirano')}`}
      </span>
      {r.status === 'zapelo' && razlog && <div className="meta" style={{ color: BOJA.zapelo, fontSize: 11, maxWidth: 240 }}>{razlog}</div>}
    </span>
  )
}

export default function SkladisteEvidencijaArtikala() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const mob = useMobitel()
  const [kartica, setKartica] = useState('stavke')
  const [status, setStatus] = useState('')
  const [gb, setGb] = useState('')
  const [radnik, setRadnik] = useState('')
  const [q, setQ] = useState('')
  const [od, setOd] = useState('')
  const [doD, setDoD] = useState('')
  const [bezPrimki, setBezPrimki] = useState(true)   // bez primki izuzetih osoba (Toni 17.12.2026.) — zadano uključeno
  const [data, setData] = useState(null)
  const [artikli, setArtikli] = useState(null)
  const [samoUpoz, setSamoUpoz] = useState(false)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [salje, setSalje] = useState(null)
  const [prikazano, setPrikazano] = useState(KORAK)
  const [osvjezi, setOsvjezi] = useState(0)
  const zahtjevBr = useRef(0)
  const vidiNalog = korisnik?.uloga === 'voditelj' || korisnik?.uloga === 'poslovodja'
  const filtri = { status, gb: gb.trim(), radnik, q: q.trim(), od, do: doD, bezPrimki }

  // Filtri idu na server (Excel izvozi točno isto) — s malom odgodom dok se tipka.
  useEffect(() => {
    if (kartica !== 'stavke') return undefined
    const br = ++zahtjevBr.current
    const tm = setTimeout(() => {
      api.evidencijaArtikala(filtri)
        .then((d) => { if (br === zahtjevBr.current) { setData(d); setPrikazano(KORAK) } })
        .catch((e) => { if (br === zahtjevBr.current) setGreska(e.message) })
    }, 250)
    return () => clearTimeout(tm)
  }, [kartica, status, gb, radnik, q, od, doD, bezPrimki, osvjezi])
  useEffect(() => {
    if (kartica !== 'artikli') return undefined
    const br = ++zahtjevBr.current
    const tm = setTimeout(() => {
      api.evidencijaPoArtiklu(q.trim(), bezPrimki)
        .then((d) => { if (br === zahtjevBr.current) setArtikli(d) })
        .catch((e) => { if (br === zahtjevBr.current) setGreska(e.message) })
    }, 250)
    return () => clearTimeout(tm)
  }, [kartica, q, bezPrimki, osvjezi])

  const excel = async () => {
    setGreska('')
    try { spremiBlob(await api.preuzmiEvidencijuArtikalaExcel(kartica === 'stavke' ? filtri : { q: q.trim(), bezPrimki }), 'evidencija-artikala.xlsx') } catch (e) { setGreska(e.message) }
  }
  const razduzi = async (r) => {
    if (salje) return
    if (!window.confirm(t('EvArt.razduziPitanje', { artikl: r.artikl, kol: `${broj(r.kolicina)} ${r.jmj || ''}`.trim(), gb: r.gb || '—' }))) return
    setGreska(''); setPoruka(''); setSalje(r.id)
    try {
      const rez = await api.evidencijaRazduzi(r.id)
      setPoruka(t('EvArt.razduzeno', { broj: rez.apross_broj }))
    } catch (e) { setGreska(e.message) }
    setSalje(null)
    setOsvjezi((n) => n + 1)
  }
  const ocisti = () => { setStatus(''); setGb(''); setRadnik(''); setQ(''); setOd(''); setDoD('') }
  const imaFiltar = !!(gb.trim() || radnik || od || doD)
  const pokaziStavke = (a) => { ocisti(); setQ(a.sifra != null ? String(a.sifra) : a.artikl); setKartica('stavke') }

  const redovi = data?.redovi || []
  const b = data?.brojevi || {}
  const vidljivi = redovi.slice(0, prikazano)
  const gumbRazduzi = (r) => (data?.apross && r.moze_razduziti) && (
    <button className="btn mali" disabled={!!salje} onClick={() => razduzi(r)} style={{ whiteSpace: 'nowrap', padding: '5px 10px', fontSize: 13, margin: 0 }}>
      {salje === r.id ? t('EvArt.razduzujem') : t('EvArt.razduzi')}
    </button>
  )
  const nalogVeza = (r) => (r.nalog_broj ? (vidiNalog
    ? <Link to={`/nalozi/${r.nalog_id}`} className="meta" style={{ fontSize: 11 }}>{r.nalog_broj}</Link>
    : <span className="meta" style={{ fontSize: 11 }}>{r.nalog_broj}</span>) : null)

  const izuzeti = (kartica === 'stavke' ? data?.izuzeti : artikli?.izuzeti) || []
  const listaArt = (artikli?.artikli || []).filter((a) => !samoUpoz || a.upozorenje)
  const brUpoz = (artikli?.artikli || []).filter((a) => a.upozorenje).length

  return (
    <Layout naslov={t('EvArt.naslov')} siroko>
      {greska && <div className="greska">{greska}</div>}
      {poruka && <div className="karta" style={{ padding: '8px 12px', background: '#d1fae5', color: '#065f46', fontWeight: 600 }}>{poruka}</div>}
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('EvArt.opis')}</p>
      <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8, alignItems: 'center' }}>
        <Cip akt={kartica === 'stavke'} onClick={() => setKartica('stavke')}>{t('EvArt.karticaStavke')}</Cip>
        <Cip akt={kartica === 'artikli'} onClick={() => setKartica('artikli')}>{t('EvArt.karticaArtikli')}</Cip>
        <span style={{ flex: 1 }} />
        {izuzeti.length > 0 && (
          <label style={{ display: 'flex', alignItems: 'center', gap: 6, margin: 0, fontSize: 14, cursor: 'pointer' }}>
            <input type="checkbox" checked={bezPrimki} onChange={(e) => setBezPrimki(e.target.checked)} style={{ width: 'auto', margin: 0 }} />
            {t('EvArt.bezPrimki', { tko: izuzeti.join(', ') })}
          </label>
        )}
        <button className="btn mali" onClick={excel} style={{ background: '#047857', whiteSpace: 'nowrap' }}>⬇ {t('EvArt.excel')}</button>
      </div>

      {kartica === 'stavke' ? (
        <>
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
            <Cip akt={status === ''} onClick={() => setStatus('')}>{t('EvArt.sve', { n: b.sve ?? 0 })}</Cip>
            <Cip akt={status === 'rezervirano'} onClick={() => setStatus('rezervirano')}>{t('EvArt.fRezervirano', { n: b.rezervirano ?? 0 })}</Cip>
            <Cip akt={status === 'izdano'} onClick={() => setStatus('izdano')}>{t('EvArt.fIzdano', { n: b.izdano ?? 0 })}</Cip>
            <Cip akt={status === 'zapelo'} onClick={() => setStatus('zapelo')}>{t('EvArt.fZapelo', { n: b.zapelo ?? 0 })}</Cip>
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('EvArt.phArtikl')} style={{ marginBottom: 6 }} />
          <MobFilteri aktivno={imaFiltar} sazetak={[gb.trim() && `GB ${gb.trim()}`, radnik, od && datum(od), doD && datum(doD)].filter(Boolean).join(' · ')}>
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginBottom: 8, alignItems: 'center' }}>
              <input value={gb} onChange={(e) => setGb(e.target.value)} placeholder={t('EvArt.phGb')} inputMode="numeric" style={{ flex: '0 1 110px', minWidth: 80 }} />
              <select value={radnik} onChange={(e) => setRadnik(e.target.value)} style={{ flex: '1 1 180px', minWidth: 0 }}>
                <option value="">{t('EvArt.sviRadnici')}</option>
                {(data?.radnici || []).map((x) => <option key={x} value={x}>{x}</option>)}
              </select>
              <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 170px' }}>
                {t('EvArt.od')}
                <input type="date" value={od} onChange={(e) => setOd(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
              </label>
              <label className="meta" style={{ display: 'flex', alignItems: 'center', gap: 6, flex: '1 1 170px' }}>
                {t('EvArt.do')}
                <input type="date" value={doD} onChange={(e) => setDoD(e.target.value)} style={{ flex: 1, minWidth: 0 }} />
              </label>
              {(imaFiltar || q || status) && <button className="btn mali sekund" onClick={ocisti} style={{ whiteSpace: 'nowrap' }}>{t('EvArt.ocisti')}</button>}
            </div>
          </MobFilteri>
          {data === null && !greska ? <Spinner /> : redovi.length === 0 ? <p className="meta">{t('EvArt.nema')}</p> : mob ? (
            <>
              <div className="karta" style={{ padding: '8px 12px', marginBottom: 8, display: 'flex', justifyContent: 'space-between', gap: 8, fontWeight: 700 }}>
                <span>{t('EvArt.ukupno')} <span className="meta" style={{ fontWeight: 400 }}>· {t('EvArt.stavki', { n: data.ukupno.stavki })}</span></span>
                <span>{eur(data.ukupno.vrijednost)}</span>
              </div>
              {vidljivi.map((r) => (
                <div key={r.id} className="karta" style={{ padding: '10px 12px', marginBottom: 8 }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'flex-start' }}>
                    <b style={{ whiteSpace: 'nowrap' }}>🚚 GB {r.gb || '—'}</b>
                    <Status r={r} />
                  </div>
                  <div style={{ fontWeight: 600, marginTop: 4 }}>{r.artikl}{r.sifra != null ? <span className="meta"> ({r.sifra})</span> : ''}</div>
                  <div className="meta">
                    {[r.radnik, `${datum(r.vrijeme)} ${sat(r.vrijeme)}`, `${t('EvArt.vanjski')}: ${r.vanjski ? t('EvArt.da') : t('EvArt.ne')}`].filter(Boolean).join(' · ')}
                  </div>
                  <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, alignItems: 'center', marginTop: 6 }}>
                    <span><b>{broj(r.kolicina)} {r.jmj}</b>{r.vrijednost != null ? <> · <b>{eur(r.vrijednost)}</b></> : ''} {nalogVeza(r)}</span>
                    {gumbRazduzi(r)}
                  </div>
                </div>
              ))}
            </>
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table className="skl-tablica">
                <thead>
                  <tr>
                    <th>{t('EvArt.gb')}</th>
                    <th>{t('EvArt.radnik')}</th>
                    <th>{t('EvArt.artikl')}</th>
                    <th>{t('EvArt.vrijeme')}</th>
                    <th>{t('EvArt.vanjski')}</th>
                    <th className="num">{t('EvArt.kolicina')}</th>
                    <th className="num">{t('EvArt.vrijednost')}</th>
                    <th>{t('EvArt.status')}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  <tr style={{ background: 'var(--svijetla, #f3f4f6)', fontWeight: 700 }}>
                    <td colSpan={5}>{t('EvArt.ukupno')} <span className="meta" style={{ fontWeight: 400 }}>· {t('EvArt.stavki', { n: data.ukupno.stavki })}</span></td>
                    <td className="num">{broj(data.ukupno.kolicina)}</td>
                    <td className="num">{eur(data.ukupno.vrijednost)}</td>
                    <td colSpan={2} />
                  </tr>
                  {vidljivi.map((r) => (
                    <tr key={r.id}>
                      <td style={{ whiteSpace: 'nowrap' }}><b>{r.gb || '—'}</b><div>{nalogVeza(r)}</div></td>
                      <td>{r.radnik || '—'}</td>
                      <td>{r.artikl}{r.sifra != null ? <span className="meta"> ({r.sifra})</span> : ''}</td>
                      <td style={{ whiteSpace: 'nowrap' }}>{datum(r.vrijeme)} <span className="meta">{sat(r.vrijeme)}</span></td>
                      <td>{r.vanjski ? t('EvArt.da') : t('EvArt.ne')}</td>
                      <td className="num">{broj(r.kolicina)} <span className="meta">{r.jmj}</span></td>
                      <td className="num">{eur(r.vrijednost)}</td>
                      <td><Status r={r} /></td>
                      <td style={{ textAlign: 'right', verticalAlign: 'middle' }}>{gumbRazduzi(r)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {redovi.length > prikazano && (
            <button className="btn mali sekund" style={{ marginTop: 10 }} onClick={() => setPrikazano((n) => n + KORAK)}>
              {t('EvArt.prikaziJos', { n: redovi.length - prikazano })}
            </button>
          )}
        </>
      ) : (
        <>
          {artikli && !artikli.apross && <p className="meta" style={{ color: '#b45309' }}>{t('EvArt.bezAprossa')}</p>}
          <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap', marginBottom: 8 }}>
            <Cip akt={!samoUpoz} onClick={() => setSamoUpoz(false)}>{t('EvArt.sviArtikli', { n: (artikli?.artikli || []).length })}</Cip>
            <Cip akt={samoUpoz} onClick={() => setSamoUpoz(true)}>{t('EvArt.samoUpozorenja', { n: brUpoz })}</Cip>
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('EvArt.phArtikl')} style={{ marginBottom: 6 }} />
          {artikli === null && !greska ? <Spinner /> : listaArt.length === 0 ? <p className="meta">{t('EvArt.nemaArtikala')}</p> : mob ? (
            listaArt.map((a) => (
              <div key={a.sifra ?? a.artikl} className="karta" style={{ padding: '10px 12px', marginBottom: 8, borderLeft: a.upozorenje ? '4px solid #b91c1c' : undefined }}>
                <div style={{ fontWeight: 600 }}>{a.artikl}{a.sifra != null ? <span className="meta"> ({a.sifra})</span> : ''}</div>
                {a.upozorenje && <div style={{ color: BOJA.zapelo, fontSize: 12, fontWeight: 700 }}>⚠ {t('EvArt.upozorenje')}</div>}
                <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', gap: 6, marginTop: 6, textAlign: 'center' }}>
                  <div><div className="meta" style={{ fontSize: 11 }}>{t('EvArt.stanjeKratko')}</div><b>{a.stanje == null ? '—' : broj(a.stanje)}</b></div>
                  <div><div className="meta" style={{ fontSize: 11 }}>{t('EvArt.rezerviranoKol')}</div><b style={{ color: BOJA.rezervirano }}>{broj(a.rezervirano)}</b></div>
                  <div><div className="meta" style={{ fontSize: 11 }}>{t('EvArt.raspolozivo')}</div><b style={{ color: a.raspolozivo != null && a.raspolozivo < 0 ? BOJA.zapelo : BOJA.izdano }}>{a.raspolozivo == null ? '—' : broj(a.raspolozivo)}</b></div>
                  <div><div className="meta" style={{ fontSize: 11 }}>{t('EvArt.izdanoKol')}</div><b>{broj(a.izdano)}</b></div>
                </div>
                <button className="btn mali sekund" style={{ marginTop: 8 }} onClick={() => pokaziStavke(a)}>{t('EvArt.pokaziStavke', { n: a.stavki })}</button>
              </div>
            ))
          ) : (
            <div style={{ overflowX: 'auto' }}>
              <table className="skl-tablica">
                <thead>
                  <tr>
                    <th>{t('EvArt.sifra')}</th>
                    <th>{t('EvArt.artikl')}</th>
                    <th className="num">{t('EvArt.stanje')}</th>
                    <th className="num">{t('EvArt.rezerviranoKol')}</th>
                    <th className="num">{t('EvArt.raspolozivo')}</th>
                    <th className="num">{t('EvArt.izdanoKol')}</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {listaArt.map((a) => (
                    <tr key={a.sifra ?? a.artikl} style={a.upozorenje ? { background: '#fef2f2' } : undefined}>
                      <td>{a.sifra ?? '—'}</td>
                      <td>{a.artikl}{a.kataloski ? <span className="meta"> · {a.kataloski}</span> : ''}
                        {a.upozorenje && <div style={{ color: BOJA.zapelo, fontSize: 12, fontWeight: 700 }}>⚠ {t('EvArt.upozorenje')}</div>}</td>
                      <td className="num">{a.stanje == null ? '—' : broj(a.stanje)}</td>
                      <td className="num" style={{ color: a.rezervirano ? BOJA.rezervirano : undefined, fontWeight: 700 }}>{broj(a.rezervirano)}
                        {a.zapelo > 0 && <div className="meta" style={{ fontSize: 11, fontWeight: 400, color: BOJA.zapelo }}>{t('EvArt.odTogaZapelo', { n: broj(a.zapelo) })}</div>}</td>
                      <td className="num" style={{ fontWeight: 700, color: a.raspolozivo != null && a.raspolozivo < 0 ? BOJA.zapelo : BOJA.izdano }}>{a.raspolozivo == null ? '—' : broj(a.raspolozivo)}</td>
                      <td className="num">{broj(a.izdano)}</td>
                      <td style={{ textAlign: 'right', verticalAlign: 'middle' }}><button className="btn mali sekund" style={{ padding: '5px 10px', fontSize: 13, whiteSpace: 'nowrap', margin: 0 }} onClick={() => pokaziStavke(a)}>{t('EvArt.pokaziStavke', { n: a.stavki })}</button></td>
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
