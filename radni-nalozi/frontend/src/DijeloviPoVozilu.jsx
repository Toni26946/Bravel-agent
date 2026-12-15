import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from './api'
import { Spinner } from './ui'
import { useT } from './i18n'

// Tok dijelova (Toni 15.12.2026.): koji je dio otišao na koje vozilo. Sve se prati po
// KATALOŠKOM broju; vozilo = GB (uz njega broj šasije i model iz registra).
//   nacin = 'vozilo' → po vozilu: koji su dijelovi išli na taj GB
//   nacin = 'kat'    → po kataloškom broju: na koja je vozila taj dio išao

const NAJVISE = 80
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
const normKat = (s) => String(s || '').toUpperCase().replace(/[^0-9A-Z]/g, '')
const eur = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const dHR = (d) => (d ? String(d).slice(0, 10).split('-').reverse().join('.') + '.' : '')

export default function DijeloviPoVozilu({ nacin = 'vozilo', vidiNalog = false }) {
  const { t } = useT()
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [q, setQ] = useState('')
  const [otv, setOtv] = useState({})
  useEffect(() => { api.dijeloviPoVozilu().then(setData).catch((e) => setGreska(e.message)) }, [])
  useEffect(() => { setOtv({}) }, [nacin])

  const vozila = (data && data.vozila) || {}
  const grupe = useMemo(() => {
    const qn = norm(q.trim())
    const qk = normKat(q)
    const redovi = ((data && data.redovi) || []).filter((r) => {
      if (!qn) return true
      const v = vozila[r.gb] || {}
      if (norm([r.gb, r.artikl, r.kataloski, r.sifra, r.broj_naloga, v.sasija, v.vozilo].join(' ')).includes(qn)) return true
      return qk.length >= 3 && ((r.kat || '').includes(qk) || normKat(v.sasija).includes(qk))
    })
    const mapa = new Map()
    for (const r of redovi) {
      const kljuc = nacin === 'kat' ? (r.kat ? 'k:' + r.kat : 'n:' + norm(r.artikl)) : 'g:' + r.gb
      let g = mapa.get(kljuc)
      if (!g) { g = { kljuc, redovi: [], iznos: 0, kolicina: 0, gbovi: new Set(), zadnje: '' }; mapa.set(kljuc, g) }
      g.redovi.push(r)
      g.iznos += r.iznos || 0
      g.kolicina += r.kolicina || 0
      g.gbovi.add(r.gb)
      if ((r.datum || '') > g.zadnje) g.zadnje = r.datum || ''
    }
    return [...mapa.values()].sort((a, b) => b.zadnje.localeCompare(a.zadnje))
  }, [data, q, nacin])

  if (greska) return <div className="greska">{greska}</div>
  if (data === null) return <Spinner />
  const vidljive = grupe.slice(0, NAJVISE)
  const otvoreno = (g) => otv[g.kljuc] ?? grupe.length <= 3

  const nalogCelija = (r) => (r.nalog_id && vidiNalog
    ? <Link to={`/nalozi/${r.nalog_id}`}>{r.broj_naloga || '#' + r.nalog_id}</Link>
    : (r.broj_naloga || (r.izvor === 'primka' ? t('Tok.sPrimke') : '')))

  return (
    <>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Tok.phTrazi')} style={{ marginBottom: 6 }} />
      {grupe.length === 0 ? <p className="meta">{t('Tok.nemaRedova')}</p> : vidljive.map((g) => {
        const prvi = g.redovi[0]
        const v = vozila[prvi.gb] || {}
        return (
          <div key={g.kljuc} className="karta" style={{ padding: 0, marginTop: 8 }}>
            <div onClick={() => setOtv((p) => ({ ...p, [g.kljuc]: !otvoreno(g) }))}
              style={{ cursor: 'pointer', padding: '8px 10px', display: 'flex', justifyContent: 'space-between', gap: 8, flexWrap: 'wrap' }}>
              {nacin === 'kat' ? (
                <span><b>{otvoreno(g) ? '▾' : '▸'} 🔩 {prvi.kataloski || t('Tok.bezKat')}</b>
                  <span className="meta"> · {prvi.artikl}</span></span>
              ) : (
                <span><b>{otvoreno(g) ? '▾' : '▸'} 🚚 GB {prvi.gb}</b>
                  <span className="meta">{v.vozilo ? ` · ${v.vozilo}` : ''}{v.sasija ? <> · {t('Tok.sasija')}: <b style={{ userSelect: 'all' }}>{v.sasija}</b></> : null}</span></span>
              )}
              <span>
                {g.iznos > 0 && <b>{eur(g.iznos)}</b>}
                <span className="meta"> · {nacin === 'kat' ? t('Tok.vozila', { n: g.gbovi.size }) + ' · ' : ''}{t('Tok.dijelova', { n: g.redovi.length })} · {dHR(g.zadnje)}</span>
              </span>
            </div>
            {otvoreno(g) && (
              <div style={{ padding: '0 10px 8px', overflowX: 'auto' }}>
                <table className="skl-tablica">
                  <thead><tr>
                    <th>{t('Tok.thDatum')}</th>
                    {nacin === 'kat' ? <th>{t('Tok.thVozilo')}</th> : <><th>{t('Tok.thDio')}</th><th>{t('Tok.thKat')}</th></>}
                    <th className="num">{t('Tok.thKol')}</th><th className="num">{t('Tok.thIznos')}</th><th>{t('Tok.thNalog')}</th>
                  </tr></thead>
                  <tbody>
                    {g.redovi.map((r, i) => {
                      const rv = vozila[r.gb] || {}
                      return (
                        <tr key={i}>
                          <td style={{ whiteSpace: 'nowrap' }}>{dHR(r.datum)}</td>
                          {nacin === 'kat' ? (
                            <td><b>GB {r.gb}</b>{rv.vozilo ? <span className="meta"> · {rv.vozilo}</span> : ''}
                              {rv.sasija ? <div className="meta">{t('Tok.sasija')}: {rv.sasija}</div> : null}</td>
                          ) : (
                            <>
                              <td>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}</td>
                              <td>{r.kataloski || <span className="meta">—</span>}</td>
                            </>
                          )}
                          <td className="num">{broj(r.kolicina)} {r.jmj}</td>
                          <td className="num">{r.iznos != null ? eur(r.iznos) : ''}</td>
                          <td>{nalogCelija(r)}</td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        )
      })}
      {grupe.length > NAJVISE && <p className="meta" style={{ marginTop: 8 }}>{t('Tok.prikazanoPrvih', { n: NAJVISE })}</p>}
    </>
  )
}
