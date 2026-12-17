import { useState } from 'react'
import { api } from './api'
import { Spinner } from './ui'
import { useT } from './i18n'

// Skladište → Izdatnice → „Bez naloga" (Toni 17.12.2026.): razduženja koja nisu vezana uz radni
// nalog (vozilo bez otvorenog naloga; primke koje se vode zasebno). U Apross NE idu sama —
// skladištar ih označi, po potrebi promijeni tip (dijelovi / osnovno sredstvo) i pošalje.
//   data = { os_gb, apross, ceka: [...], poslano: [...] }   osvjezi = ponovno učitaj popis

const eur = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const dHR = (d) => (d ? String(d).slice(0, 10).split('-').reverse().join('.') + '.' : '')

export default function IzdatniceBezNaloga({ data, osvjezi }) {
  const { t } = useT()
  const [ozn, setOzn] = useState({})          // { id: true } — označeno za slanje
  const [gbUnos, setGbUnos] = useState({})    // { id: 'tekst' } — otvoreno polje za promjenu GB-a
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [rezultat, setRezultat] = useState(null)   // { poslano: [...], greske: [...] } nakon slanja

  if (data === null) return <Spinner />
  const ceka = data.ceka || []
  const oznaceni = ceka.filter((r) => ozn[r.id])
  const iznos = oznaceni.reduce((s, r) => s + (r.iznos || 0), 0)
  const tipTekst = (tip) => t(tip === 'osnovno' ? 'IzdBn.tipOsnovno' : 'IzdBn.tipDijelovi')

  const uradi = async (posao) => {
    setGreska('')
    try { await posao(); await osvjezi() } catch (e) { setGreska(e.message) }
  }
  const postaviTip = (r, tip) => uradi(() => api.urediIzdatnicuBezNaloga(r.id, { tip }))
  const spremiGb = (r) => {
    const gb = (gbUnos[r.id] || '').trim()
    if (!gb) return
    return uradi(async () => {
      await api.urediIzdatnicuBezNaloga(r.id, { gb })
      setGbUnos((p) => { const n = { ...p }; delete n[r.id]; return n })
    })
  }
  const vrati = (r) => uradi(async () => {
    await api.vratiIzdatnicuBezNaloga(r.id)
    setOzn((p) => { const n = { ...p }; delete n[r.id]; return n })
  })
  const posalji = async () => {
    if (!oznaceni.length || radi) return
    setGreska(''); setRezultat(null); setRadi(true)
    try {
      const rez = await api.posaljiIzdatniceBezNaloga(oznaceni.map((r) => r.id))
      setRezultat(rez)
      setOzn({})
      await osvjezi()
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  // Poslane: jedna kartica po Apross izdatnici (vozilo + tip), najnovije prvo.
  const poslane = []
  for (const r of data.poslano || []) {
    let g = poslane.find((x) => x.apross_broj === r.apross_broj)
    if (!g) { g = { apross_broj: r.apross_broj, gb: r.gb, tip: r.tip, datum: r.datum, stavke: [] }; poslane.push(g) }
    g.stavke.push(r)
  }

  return (
    <div className="izd-bn">
      {greska && <div className="greska">{greska}</div>}
      <p className="meta" style={{ margin: '0 0 8px' }}>{t('IzdBn.opis')}</p>
      {rezultat && (
        <div className="karta" style={{ padding: '8px 12px', marginBottom: 8 }}>
          {(rezultat.poslano || []).map((x) => (
            <div key={x.apross_broj} style={{ color: '#047857', fontWeight: 600 }}>
              ✓ {t('IzdBn.rezOk', { gb: x.gb, tip: tipTekst(x.tip), broj: x.apross_broj, n: x.stavki })}
            </div>
          ))}
          {(rezultat.greske || []).map((x, i) => (
            <div key={i} style={{ color: '#b45309', fontWeight: 600 }}>⚠ {t('IzdBn.rezGreska', { gb: x.gb, greska: x.greska })}</div>
          ))}
        </div>
      )}
      {ceka.length === 0 ? <p className="meta">{t('IzdBn.nema')}</p> : (
        <>
          {ceka.map((r) => (
            <div key={r.id} className={'izd-bn-red' + (ozn[r.id] ? ' da' : '')}>
              <input type="checkbox" className="izd-bn-kuc" checked={!!ozn[r.id]} aria-label={r.artikl}
                onChange={(e) => setOzn((p) => ({ ...p, [r.id]: e.target.checked }))} />
              <div className="izd-bn-glava">
                <b>🚚 GB {r.gb}</b> · {r.sifra ? <span className="meta">{r.sifra} </span> : ''}<b>{r.artikl}</b>
                <div className="meta">
                  {broj(r.kolicina)} {r.jmj}{r.iznos != null ? ` · ${eur(r.iznos)}` : ''}
                  {r.broj_otpremnice ? ` · ${t('IzdBn.primka', { b: r.broj_otpremnice })}` : ''}
                  {` · ${t('IzdBn.razduzio', { tko: r.kreirao || '—', d: dHR(r.datum) })}`}
                </div>
                {r.apross_greska && <div style={{ color: '#b45309', fontSize: 12.5, fontWeight: 600 }}>⚠ {r.apross_greska}</div>}
                {gbUnos[r.id] !== undefined && (
                  <div style={{ display: 'flex', gap: 6, marginTop: 6, alignItems: 'center' }}>
                    <input value={gbUnos[r.id]} placeholder="GB" maxLength={20} style={{ width: 90, margin: 0 }} autoFocus
                      onChange={(e) => setGbUnos((p) => ({ ...p, [r.id]: e.target.value.toUpperCase() }))}
                      onKeyDown={(e) => { if (e.key === 'Enter') spremiGb(r) }} />
                    <button className="btn mali" onClick={() => spremiGb(r)}>✓</button>
                    <button className="btn sekund mali" onClick={() => setGbUnos((p) => { const n = { ...p }; delete n[r.id]; return n })}>✕</button>
                  </div>
                )}
              </div>
              <div className="izd-bn-radnje">
                <select className={'izd-bn-tip' + (r.tip === 'osnovno' ? ' os' : '')} value={r.tip} onChange={(e) => postaviTip(r, e.target.value)}>
                  <option value="dijelovi">{t('IzdBn.tipDijelovi')}</option>
                  <option value="osnovno">{t('IzdBn.tipOsnovno')}</option>
                </select>
                {gbUnos[r.id] === undefined && (
                  <button className="btn sekund mali" title={t('IzdBn.gbUredi')} onClick={() => setGbUnos((p) => ({ ...p, [r.id]: '' }))}>✏️ GB</button>
                )}
                <button className="btn sekund mali" title={t('IzdBn.vratiTitle')} onClick={() => vrati(r)}>{t('IzdBn.vrati')}</button>
              </div>
            </div>
          ))}
          <div className="karta izd-bn-dno">
            <div style={{ flex: '1 1 220px', minWidth: 0 }}>
              <b>{t('IzdBn.oznaceno', { n: oznaceni.length, m: ceka.length })}{oznaceni.length ? ` · ${eur(iznos)}` : ''}</b>
              <div className="meta" style={{ fontSize: 12 }}>{data.apross ? t('IzdBn.napomena') : t('IzdBn.bezAprossa')}</div>
            </div>
            <button className="btn sekund mali" onClick={() => setOzn(oznaceni.length === ceka.length ? {} : Object.fromEntries(ceka.map((r) => [r.id, true])))}>
              {oznaceni.length === ceka.length ? t('IzdBn.odznaci') : t('IzdBn.oznaciSve')}
            </button>
            <button className="btn" disabled={!oznaceni.length || radi || !data.apross} onClick={posalji}>
              {radi ? t('IzdBn.saljem') : t('IzdBn.posalji', { n: oznaceni.length })}
            </button>
          </div>
        </>
      )}
      {poslane.length > 0 && (
        <>
          <h3 style={{ margin: '16px 0 6px', fontSize: 15 }}>{t('IzdBn.poslanoNaslov')}</h3>
          {poslane.slice(0, 40).map((g) => (
            <div key={g.apross_broj} className="izd-bn-red poslano">
              <div className="izd-bn-glava">
                <b>🚚 GB {g.gb}</b> · {t('IzdBn.poslanoRed', { n: g.stavke.length, tip: tipTekst(g.tip) })}
                <div className="meta">✓ Apross #{g.apross_broj} · {dHR(g.datum)} · {g.stavke.map((s) => s.artikl).join(', ')}</div>
              </div>
            </div>
          ))}
        </>
      )}
    </div>
  )
}
