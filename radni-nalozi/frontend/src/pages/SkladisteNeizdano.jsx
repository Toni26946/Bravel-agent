import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { hrDatum } from '../pregledi'

// 📦⏳ „Ušlo, nije izašlo" (Toni 09.12.2026.): dijelovi zaprimljeni primkom koji još nisu
// izdani na radni nalog — koliko dana stoje, dobavljač, primka, iznos. Skladištar i voditelji.
// Kad je primka u Aprossu, „nije izdano" = stanje u Aprossu (vidi backend app/neizdano.py).

const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
const FILTRI = [0, 7, 30]

export default function SkladisteNeizdano() {
  const { t } = useT()
  const [dani, setDani] = useState(7)
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [q, setQ] = useState('')
  useEffect(() => { api.neizdano(0).then(setData).catch((e) => setGreska(e.message)) }, [])

  const svi = data?.redovi || []
  const qn = norm(q.trim())
  const vidljivi = svi
    .filter((r) => !dani || r.dani > dani)
    .filter((r) => !qn || norm([r.artikl, r.sifra, r.dobavljac, r.broj_otpremnice, r.apross_primka, ...(r.za_gb || [])].join(' ')).includes(qn))
  const iznos = vidljivi.reduce((s, r) => s + (r.iznos || 0), 0)
  const brojZa = (g) => svi.filter((r) => !g || r.dani > g).length

  return (
    <Layout naslov={t('Neizdano.naslov')}>
      {greska && <div className="greska">{greska}</div>}
      <p className="meta" style={{ marginTop: 0 }}>{t('Neizdano.opis')}</p>
      {data && !data.apross && <p className="meta" style={{ color: '#b45309' }}>{t('Neizdano.bezAprossa')}</p>}
      <div className="btn-red" style={{ flexWrap: 'wrap', marginBottom: 8 }}>
        {FILTRI.map((g) => (
          <button key={g} className={'btn mali' + (dani === g ? '' : ' sekund')} onClick={() => setDani(g)}>
            {g ? t('Neizdano.starije', { d: g, n: brojZa(g) }) : t('Neizdano.sve', { n: brojZa(0) })}
          </button>
        ))}
      </div>
      <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Neizdano.trazi')} style={{ marginBottom: 6 }} />
      {data === null && !greska ? <Spinner /> : vidljivi.length === 0 ? <p className="meta">{t('Neizdano.nema')}</p> : (
        <>
          <p style={{ margin: '4px 0 6px' }}>{t('Neizdano.ukupno', { n: vidljivi.length })} <b>{eur(iznos)}</b></p>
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
                  <th>{t('Neizdano.za')}</th>
                </tr>
              </thead>
              <tbody>
                {vidljivi.map((r) => (
                  <tr key={`${r.primka_id}-${r.idx}`}>
                    <td className="num" style={{ fontWeight: 700, color: r.dani > 30 ? '#b91c1c' : r.dani > 7 ? '#b45309' : undefined }}>{r.dani}</td>
                    <td>{r.artikl}{r.sifra ? <span className="meta"> · {r.sifra}</span> : ''}</td>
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
                    <td style={{ whiteSpace: 'nowrap' }}>
                      {[...(r.za_gb || []).map((g) => `GB ${g}`), r.skladiste ? t('Neizdano.skladiste') : ''].filter(Boolean).join(', ') || '—'}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </Layout>
  )
}
