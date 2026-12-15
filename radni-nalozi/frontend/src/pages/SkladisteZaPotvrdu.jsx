import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { hrDatum } from '../pregledi'

// ✅✏️ Skladište → „Za potvrdu" (Toni 14.12.2026.): sustav predloži kamo je otišla svaka stavka
// iz „Ušlo, nije izašlo", skladištar jednim dodirom potvrdi ili ispravi. Ništa se ne briše;
// ✅ „nalog" razdužuje stavku na nalog (izdatnica → Apross kad nalog bude gotov).
// Svaki ✏️ „na policu" postaje pravilo za tu šifru. Backend: routers/za_potvrdu.py.

const eur = (n) => (n == null ? '' : n.toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const eur0 = (n) => (n == null ? '0 €' : Math.round(n).toLocaleString('hr-HR') + ' €')
const broj = (n) => (n == null ? '' : Number(n).toLocaleString('hr-HR'))
const IKONA = { nalog: '🔧', polica: '📦', sumnjivo: '⚠️' }
const BOJA = { visoka: '#15803d', srednja: '#b45309', niska: '#6b7280' }
const KORAK = 40

function Kartica({ s, onGotovo, t, jezik }) {
  const [uredi, setUredi] = useState(false)
  const [vrsta, setVrsta] = useState('nalog')
  const [gb, setGb] = useState('')
  const [napomena, setNapomena] = useState('')
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [odabran, setOdabran] = useState(null)   // kandidat „na koje je vozilo otišlo" čeka potvrdu
  const tekst = jezik === 'hr' ? s.tekst : (s.tekst_en || s.tekst)
  const kandidati = s.vrsta === 'nalog' ? [] : (s.kandidati || [])

  const posalji = async (poziv) => {
    setRadi(true); setGreska('')
    try { onGotovo(await poziv()) } catch (e) { setGreska(e.message); setRadi(false) }
  }
  return (
    <div className="karta" style={{ padding: '10px 12px', marginBottom: 8, borderLeft: `4px solid ${BOJA[s.pouzdanost] || '#999'}` }}>
      <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', flexWrap: 'wrap' }}>
        <b style={{ flex: '1 1 200px', minWidth: 0 }}>{s.artikl}{s.sifra ? <span className="meta"> · {s.sifra}</span> : ''}</b>
        <b>{eur(s.iznos)}</b>
      </div>
      <div className="meta">
        {broj(s.neizdano)} {s.jedinica}{s.neizdano !== s.primljeno ? ` / ${broj(s.primljeno)}` : ''} · {s.dobavljac || '—'} ·{' '}
        <Link to={`/skladiste/primke?primka=${s.primka_id}`} style={{ color: 'var(--plava)', fontWeight: 600 }}>📥 {s.broj_otpremnice || `#${s.primka_id}`}</Link>
        {s.datum ? ` · ${hrDatum(s.datum)}` : ''}
      </div>
      <div style={{ margin: '6px 0' }}>
        {s.greska_unosa && <div style={{ fontWeight: 700, color: '#b91c1c' }}>❗ {t('ZaPotvrdu.greskaUnosa')}</div>}
        <span style={{ fontWeight: 600 }}>{IKONA[s.vrsta]} {t('ZaPotvrdu.vrsta_' + s.vrsta)}</span>
        <span className="meta" style={{ color: BOJA[s.pouzdanost] }}> · {t('ZaPotvrdu.pouz_' + s.pouzdanost)}</span>
        <div>{tekst}</div>
      </div>
      {greska && <div className="greska" style={{ marginBottom: 6 }}>{greska}</div>}
      {kandidati.length > 0 && !uredi && (
        <div style={{ margin: '4px 0 8px' }}>
          <div className="meta">{t('ZaPotvrdu.mozdaVozilo')}</div>
          <div className="btn-red" style={{ gap: 6, flexWrap: 'wrap' }}>
            {kandidati.map((k) => (
              <button key={k.nalog_id} className={'btn mali' + (odabran?.nalog_id === k.nalog_id ? '' : ' sekund')} disabled={radi}
                title={jezik === 'hr' ? k.razlog_hr : (k.razlog_en || k.razlog_hr)}
                onClick={() => setOdabran(odabran?.nalog_id === k.nalog_id ? null : k)}>
                🔧 GB {k.gb} · {k.nalog_broj}
              </button>
            ))}
          </div>
          {odabran && (
            <div className="karta" role="status" style={{ padding: '8px 10px', margin: '6px 0 0' }}>
              <div className="meta">{jezik === 'hr' ? odabran.razlog_hr : (odabran.razlog_en || odabran.razlog_hr)}</div>
              <div style={{ fontWeight: 600, margin: '4px 0' }}>
                {t('ZaPotvrdu.razduziPitanje', { kol: broj(s.neizdano), jed: s.jedinica || '', gb: odabran.gb, nalog: odabran.nalog_broj })}
              </div>
              <div className="btn-red" style={{ gap: 8 }}>
                <button className="btn" disabled={radi}
                  onClick={() => posalji(() => api.zaPotvrduIspravi(s.id, { vrsta: 'nalog', gb: odabran.gb, nalog_id: odabran.nalog_id }))}>
                  🔧 {t('ZaPotvrdu.razduziDa')}
                </button>
                <button className="btn sekund" disabled={radi} onClick={() => setOdabran(null)}>{t('ZaPotvrdu.odustani')}</button>
              </div>
            </div>
          )}
        </div>
      )}
      {!uredi ? (
        <div className="btn-red" style={{ gap: 8, flexWrap: 'wrap' }}>
          <button className="btn" disabled={radi} onClick={() => posalji(() => api.zaPotvrduPotvrdi(s.id))}>
            ✅ {s.vrsta === 'nalog' ? t('ZaPotvrdu.potvrdiNalog') : t('ZaPotvrdu.dobro')}
          </button>
          {s.vrsta !== 'polica' && (
            <button className="btn sekund" disabled={radi} onClick={() => posalji(() => api.zaPotvrduIspravi(s.id, { vrsta: 'polica' }))}>
              📦 {t('ZaPotvrdu.naPoliciJe')}
            </button>
          )}
          <button className="btn sekund" disabled={radi} onClick={() => setUredi(true)}>✏️ {t('ZaPotvrdu.ispravi')}</button>
        </div>
      ) : (
        <div style={{ display: 'grid', gap: 6 }}>
          <label className="meta">{t('ZaPotvrdu.stvarno')}
            <select value={vrsta} onChange={(e) => setVrsta(e.target.value)} style={{ width: '100%' }}>
              <option value="nalog">{t('ZaPotvrdu.i_nalog')}</option>
              <option value="polica">{t('ZaPotvrdu.i_polica')}</option>
              <option value="kriva">{t('ZaPotvrdu.i_kriva')}</option>
            </select>
          </label>
          {vrsta === 'nalog' && (
            <input value={gb} onChange={(e) => setGb(e.target.value)} placeholder={t('ZaPotvrdu.gb')} inputMode="text" />
          )}
          {vrsta !== 'nalog' && (
            <input value={napomena} onChange={(e) => setNapomena(e.target.value)}
              placeholder={vrsta === 'kriva' ? t('ZaPotvrdu.napomenaKriva') : t('ZaPotvrdu.napomena')} />
          )}
          <div className="btn-red" style={{ gap: 8 }}>
            <button className="btn" disabled={radi} onClick={() => posalji(() => api.zaPotvrduIspravi(s.id, { vrsta, gb, napomena }))}>{t('ZaPotvrdu.spremi')}</button>
            <button className="btn sekund" disabled={radi} onClick={() => setUredi(false)}>{t('ZaPotvrdu.odustani')}</button>
          </div>
        </div>
      )}
    </div>
  )
}

export default function SkladisteZaPotvrdu() {
  const { t, jezik } = useT()
  const [stanje, setStanje] = useState('ceka')
  const [vrsta, setVrsta] = useState('')
  const [pouz, setPouz] = useState('')
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [koliko, setKoliko] = useState(KORAK)
  const [bilj, setBilj] = useState(null)   // rezultat provjere pravila nakon ✏️ „na policu"
  const nakonOdluke = (rez) => { setBilj(rez?.provjera || null); ucitaj() }
  const ucitaj =() => api.zaPotvrdu(stanje, vrsta, pouz).then(setData).catch((e) => setGreska(e.message))
  useEffect(() => { setData(null); setKoliko(KORAK); ucitaj() }, [stanje, vrsta, pouz]) // eslint-disable-line react-hooks/exhaustive-deps

  const saz = data?.sazetak
  const stavke = data?.stavke || []
  return (
    <Layout naslov={t('ZaPotvrdu.naslov')}>
      {greska && <div className="greska">{greska}</div>}
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('ZaPotvrdu.opis')}</p>
      {saz && (
        <p style={{ margin: '4px 0 8px' }}>
          <b>{t('ZaPotvrdu.ceka', { n: saz.ceka.n })}</b> · {eur0(saz.ceka.eur)}
          {' — '}<span className="meta">{t('ZaPotvrdu.odluceno', { n: saz.odluceno.n })} · {eur0(saz.odluceno.eur)}</span>
        </p>
      )}
      <div className="btn-red" style={{ flexWrap: 'wrap', marginBottom: 6, gap: 6 }}>
        {[['ceka', t('ZaPotvrdu.tabCeka')], ['odluceno', t('ZaPotvrdu.tabOdluceno')]].map(([k, txt]) => (
          <button key={k} className={'btn mali' + (stanje === k ? '' : ' sekund')} onClick={() => setStanje(k)}>{txt}</button>
        ))}
        <select value={vrsta} onChange={(e) => setVrsta(e.target.value)} aria-label={t('ZaPotvrdu.vrsta')}>
          <option value="">{t('ZaPotvrdu.sveVrste')}</option>
          {['sumnjivo', 'nalog', 'polica'].map((v) => (
            <option key={v} value={v}>{IKONA[v]} {t('ZaPotvrdu.vrsta_' + v)}{stanje === 'ceka' && saz?.po_vrsti?.[v] ? ` (${saz.po_vrsti[v].n})` : ''}</option>
          ))}
        </select>
        <select value={pouz} onChange={(e) => setPouz(e.target.value)} aria-label={t('ZaPotvrdu.pouzdanost')}>
          <option value="">{t('ZaPotvrdu.svaSigurnost')}</option>
          {['visoka', 'srednja', 'niska'].map((v) => (
            <option key={v} value={v}>{t('ZaPotvrdu.pouz_' + v)}{stanje === 'ceka' && saz?.po_pouzdanosti?.[v] ? ` (${saz.po_pouzdanosti[v].n} · ${eur0(saz.po_pouzdanosti[v].eur)})` : ''}</option>
          ))}
        </select>
      </div>
      {bilj && (
        <div className="karta" role="status" style={{ padding: '8px 12px', marginBottom: 8, borderLeft: `4px solid ${bilj.stanje === 'provjereno' ? '#16a34a' : '#d97706'}` }}>
          {t(bilj.stanje === 'provjereno' ? 'ZaPotvrdu.praviloOk' : 'ZaPotvrdu.praviloProvjera',
            { tekst: jezik === 'hr' ? bilj.tekst : (bilj.tekst_en || bilj.tekst) })}
        </div>
      )}
      {data === null && !greska ? <Spinner /> : stavke.length === 0 ? <p className="meta">{t('ZaPotvrdu.nema')}</p> : (
        <>
          {stavke.slice(0, koliko).map((s) => (
            stanje === 'ceka'
              ? <Kartica key={s.id} s={s} t={t} jezik={jezik} onGotovo={nakonOdluke} />
              : (
                <div key={s.id} className="karta" style={{ padding: '8px 12px', marginBottom: 6 }}>
                  <b>{s.artikl}</b> <span className="meta">· {eur(s.iznos)}</span>
                  <div className="meta">
                    {s.stanje === 'potvrdjeno' ? '✅' : '✏️'} {t('ZaPotvrdu.vrsta_' + (s.odluka_vrsta === 'kriva' ? 'kriva' : s.odluka_vrsta))}
                    {s.odluka_gb ? ` · GB ${s.odluka_gb}` : ''}{s.odluka_napomena ? ` · ${s.odluka_napomena}` : ''}
                    {s.odlucio ? ` · ${s.odlucio}` : ''}
                  </div>
                </div>
              )
          ))}
          {stavke.length > koliko && (
            <button className="btn sekund" onClick={() => setKoliko((k) => k + KORAK)}>{t('ZaPotvrdu.vise', { n: stavke.length - koliko })}</button>
          )}
        </>
      )}
    </Layout>
  )
}
