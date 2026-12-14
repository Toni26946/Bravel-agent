import { useEffect, useMemo, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'

// 📋 Inventura neizdanih dijelova (Toni 14.12.2026.): skladištar hoda s mobitelom po policama i za svaki
// artikl upiše koliko ga STVARNO ima, ili „nema — ugrađeno na vozilo (GB)". Poredano po polici pa po iznosu.
// Ovdje se samo bilježi — ništa se ne knjiži u Apross niti razdužuje (backend routers/neizdano_brojanje.py).

const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')

function Red({ r, onSpremljeno }) {
  const { t } = useT()
  const [kol, setKol] = useState('')
  const [gbOtvoren, setGbOtvoren] = useState(false)
  const [gb, setGb] = useState('')
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [uredi, setUredi] = useState(false)
  const b = r.brojano

  const spremi = async (stvarno, gbVal = null) => {
    setRadi(true); setGreska('')
    try {
      await api.neizdanoBrojanjeUpisi(r.sifra, stvarno, gbVal)
      setKol(''); setGb(''); setGbOtvoren(false); setUredi(false)
      onSpremljeno()
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }
  const ponisti = async () => {
    setRadi(true); setGreska('')
    try { await api.neizdanoBrojanjePonisti(r.sifra); onSpremljeno() } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  return (
    <div className="karta" style={{ padding: '10px 12px', marginBottom: 8, borderLeft: `4px solid ${b ? 'var(--zelena, #16a34a)' : 'var(--rub, #ccc)'}` }}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <b style={{ fontSize: 16, color: r.lokacija ? 'var(--plava, #2563eb)' : undefined }}>{r.lokacija || t('NeizdanoBr.bezPolice')}</b>
        <span className="meta">{eur(r.iznos)}</span>
      </div>
      <div style={{ fontWeight: 600, marginTop: 2 }}>{r.artikl} <span className="meta">· {r.sifra}</span></div>
      <div className="meta">
        {t('NeizdanoBr.ocekivano')}: <b style={{ color: 'var(--tekst)' }}>{broj(r.neizdano)} {r.jedinica}</b>
        {' · '}{r.dobavljac || '—'}
        {r.za_gb?.length ? ` · GB ${r.za_gb.join(', ')}` : ''}
      </div>
      {b && !uredi ? (
        <div style={{ marginTop: 6 }}>
          <span style={{ color: '#047857', fontWeight: 700 }}>
            ✓ {b.gb ? t('NeizdanoBr.ugradenoNa', { gb: b.gb }) : t('NeizdanoBr.naPolici', { n: broj(b.stvarno), j: r.jedinica })}
          </span>
          {b.stvarno !== b.ocekivano && !b.gb && <span style={{ color: '#b45309', marginLeft: 6 }}>({t('NeizdanoBr.razlika', { n: broj(b.stvarno - b.ocekivano) })})</span>}
          <div className="btn-red" style={{ marginTop: 6 }}>
            <button className="btn sekund mali" onClick={() => setUredi(true)} disabled={radi}>{t('NeizdanoBr.promijeni')}</button>
            <button className="btn sekund mali" onClick={ponisti} disabled={radi}>{t('NeizdanoBr.ponisti')}</button>
          </div>
        </div>
      ) : (
        <div style={{ marginTop: 8 }}>
          <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
            <input type="number" inputMode="decimal" step="any" min="0" placeholder={t('NeizdanoBr.stvarno')} value={kol}
              onChange={(e) => setKol(e.target.value)} style={{ flex: 1, minWidth: 0, fontSize: 18, margin: 0 }} />
            <button className="btn" disabled={radi || kol === '' || Number(kol) < 0} onClick={() => spremi(Number(kol))}>{radi ? '…' : t('NeizdanoBr.spremi')}</button>
          </div>
          {!gbOtvoren ? (
            <button className="btn sekund mali" style={{ marginTop: 8 }} onClick={() => setGbOtvoren(true)}>{t('NeizdanoBr.nemaGumb')}</button>
          ) : (
            <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8 }}>
              <input inputMode="numeric" placeholder={t('NeizdanoBr.gbPh')} value={gb} onChange={(e) => setGb(e.target.value.replace(/[^0-9A-Za-z]/g, ''))}
                style={{ flex: 1, minWidth: 0, margin: 0 }} />
              <button className="btn" disabled={radi || !gb} onClick={() => spremi(0, gb)}>{t('NeizdanoBr.potvrdi')}</button>
              <button className="btn sekund mali" onClick={() => { setGbOtvoren(false); setGb('') }}>✕</button>
            </div>
          )}
        </div>
      )}
      {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
    </div>
  )
}

export default function SkladisteNeizdanoBrojanje() {
  const { t } = useT()
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [q, setQ] = useState('')
  const [samoOstalo, setSamoOstalo] = useState(true)
  const ucitaj = () => api.neizdanoBrojanje().then(setData).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])

  const qn = norm(q.trim())
  const vidljivi = useMemo(() => (data?.redovi || [])
    .filter((r) => !samoOstalo || !r.brojano)
    .filter((r) => !qn || norm([r.artikl, r.sifra, r.lokacija, r.dobavljac].join(' ')).includes(qn)), [data, samoOstalo, qn])

  return (
    <Layout naslov={t('NeizdanoBr.naslov')}>
      {greska && <div className="greska">{greska}</div>}
      <p className="meta" style={{ marginTop: 0 }}>{t('NeizdanoBr.opis')}</p>
      <p style={{ margin: '4px 0' }}><Link to="/skladiste/neizdano">← {t('Neizdano.naslov')}</Link></p>
      {data === null && !greska ? <Spinner /> : data && (
        <>
          <p style={{ margin: '6px 0' }}>
            {t('NeizdanoBr.napredak', { a: data.prebrojano, b: data.ukupno })} <b>{eur(data.iznos_prebrojano)}</b> / {eur(data.iznos)}
          </p>
          <div style={{ height: 8, background: 'var(--rub, #ddd)', borderRadius: 4, marginBottom: 8, overflow: 'hidden' }}>
            <div style={{ width: `${data.ukupno ? (100 * data.prebrojano) / data.ukupno : 0}%`, height: '100%', background: 'var(--zelena, #16a34a)' }} />
          </div>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('NeizdanoBr.trazi')} style={{ marginBottom: 6 }} />
          <label className="meta" style={{ display: 'flex', gap: 6, alignItems: 'center', marginBottom: 8 }}>
            <input type="checkbox" checked={samoOstalo} onChange={(e) => setSamoOstalo(e.target.checked)} style={{ width: 'auto', margin: 0 }} />
            {t('NeizdanoBr.samoOstalo')}
          </label>
          {vidljivi.length === 0 ? <p className="meta">{t('NeizdanoBr.nemaRedova')}</p>
            : vidljivi.map((r) => <Red key={r.sifra} r={r} onSpremljeno={ucitaj} />)}
        </>
      )}
    </Layout>
  )
}
