import { useState } from 'react'
import { api } from './api'
import { Spinner } from './ui'
import { useT } from './i18n'
import { hrDatum } from './pregledi'

// 🔩 Predloženi dijelovi po operaciji na RADNOM NALOGU (Toni 08.12.2026.) — samo ured /
// poslovođa / skladište; mehaničarska stranica se NE mijenja. Klik na dio pokaže stanje u
// skladištu (Apross), policu (inventura), je li već naručen i je li stigao dio rezerviran za
// drugi nalog. Nema ga ili ga je premalo → „Naruči" (postojeći tok: dio za naručiti na nalogu).

const broj = (x) => (x == null ? '—' : Number.isInteger(x) ? String(x) : String(x).replace('.', ','))
const dan = (s) => (s ? hrDatum(String(s).slice(0, 10)) : '')

export default function PredlozeniDijelovi({ nalog, naGresku, onNaruceno }) {
  const { t } = useT()
  const ops = (nalog.operacije || []).filter((o) => !(o.zadaci || []).length || o.zadaci.some((z) => !z.gotovo))
  const [op, setOp] = useState(null)
  const [lista, setLista] = useState(null)
  const [dio, setDio] = useState(null)
  const [st, setSt] = useState(null)
  const [radi, setRadi] = useState(false)
  const [poruka, setPoruka] = useState('')
  if (!ops.length) return null

  const ucitaj = (id) => {
    if (op === id) { setOp(null); return }
    setOp(id); setLista(null); setDio(null); setPoruka('')
    api.prijedloziNarudzbe({ operacija_id: id })
      .then((l) => setLista(Array.isArray(l) ? l : []))
      .catch((e) => { setLista([]); naGresku(e.message) })
  }
  const stanje = (d) => api.stanjeDijela({ sifra: d.sifra, kataloski: d.kataloski, naziv: d.naziv, nalog_id: nalog.id })
    .then(setSt).catch((e) => naGresku(e.message))
  const otvori = (d) => {
    if (dio === d) { setDio(null); return }
    setDio(d); setSt(null); setPoruka(''); stanje(d)
  }
  const naruci = async () => {
    setRadi(true)
    try {
      await api.dodajNarudzbu(nalog.id, { naziv: dio.naziv, kataloski: dio.kataloski || null,
        kolicina: dio.kolicina || 1, jmj: dio.jmj || 'kom' })
      setPoruka(t('StanjeDijela.naruceno', { n: dio.naziv }))
      onNaruceno && onNaruceno()
      await stanje(dio)
    } catch (e) { naGresku(e.message) }
    setRadi(false)
  }

  const treba = dio?.kolicina || 1
  const rez = (st?.rezervirano || []).reduce((s, x) => s + (x.kolicina || 0), 0)
  // Apross ne javlja stanje (nije dostupan / nema šifre) → brojka s police iz inventure
  const naPolici = (st?.police || []).reduce((s, p) => s + (p.kolicina || 0), 0)
  const ukupno = st?.stanje ?? (naPolici > 0 ? naPolici : null)
  const slobodno = ukupno == null ? null : Math.max(0, ukupno - rez)
  const vecOvdje = (st?.naruceno || []).some((x) => x.ovaj_nalog)
  const premalo = st && (slobodno == null || slobodno < treba)

  return (
    <div className="karta sd-blok no-print">
      <div className="sekcija-naslov" style={{ marginTop: 0 }}>🔩 {t('StanjeDijela.naslov')}</div>
      <div className="btn-red" style={{ flexWrap: 'wrap' }}>
        {ops.map((o) => (
          <button key={o.id} className={'btn mali' + (op === o.id ? '' : ' sekund')} onClick={() => ucitaj(o.id)}>
            {o.kategorija}
          </button>
        ))}
      </div>
      {op && lista === null && <Spinner />}
      {op && lista && lista.length === 0 && <p className="meta">{t('StanjeDijela.nema')}</p>}
      {op && lista && lista.length > 0 && (
        <div className="sd-lista">
          {lista.map((d, i) => (
            <button key={i} className={'sd-dio' + (dio === d ? ' sd-odabran' : '')} onClick={() => otvori(d)}>
              <b>{d.naziv}</b>
              <span className="meta">{[d.kataloski, d.kolicina && `${broj(d.kolicina)} ${d.jmj || ''}`,
                d.izvor === 'ai' ? t('StanjeDijela.aiPrijedlog') : d.izvor === 'gb' ? t('StanjeDijela.isto') : ''].filter(Boolean).join(' · ')}</span>
            </button>
          ))}
        </div>
      )}
      {dio && (
        <div className="sd-stanje">
          {st === null ? <Spinner /> : (
            <>
              <div className="sd-red">
                <span>{t('StanjeDijela.naStanju')}</span>
                <b>{st.stanje != null ? `${broj(st.stanje)} ${dio.jmj || ''}`
                  : ukupno != null ? t('StanjeDijela.poInventuri', { n: broj(ukupno) })
                  : st.apross ? t('StanjeDijela.nemaSifre') : t('StanjeDijela.bezAprossa')}</b>
              </div>
              {st.skladista.length > 1 && st.skladista.map((s, i) => (
                <div key={i} className="sd-red meta"><span>· {s.naziv}</span><span>{broj(s.stanje)}</span></div>
              ))}
              <div className="sd-red">
                <span>{t('StanjeDijela.polica')}</span>
                <b>{st.police.length ? st.police.map((p) => `${p.regal}/${p.polica} (${broj(p.kolicina)})`).join(', ') : '—'}</b>
              </div>
              <div className="sd-red">
                <span>{t('StanjeDijela.vecNaruceno')}</span>
                <b>{st.naruceno.length ? '' : t('StanjeDijela.ne')}</b>
              </div>
              {st.naruceno.map((x) => (
                <div key={x.id} className="meta sd-pod">
                  {x.ovaj_nalog ? t('StanjeDijela.ovajNalog') : x.skladiste ? t('StanjeDijela.zaSkladiste') : `${x.nalog_broj || ''} · GB ${x.gb || ''}`}
                  {' · '}{broj(x.kolicina)} {x.jmj} · {t('Faza.' + (x.status === 'djelomicno' ? 'naruceno' : x.status))}
                  {x.naruceno_kad ? ' · ' + dan(x.naruceno_kad) : ' · ' + dan(x.trazeno)}
                  {x.rok ? ' · ' + t('StanjeDijela.rok', { d: dan(x.rok) }) : ''}
                  {x.dobavljac ? ' · ' + x.dobavljac : ''}
                </div>
              ))}
              <div className="sd-red">
                <span>{t('StanjeDijela.rezervirano')}</span>
                <b>{st.rezervirano.length ? '' : t('StanjeDijela.ne')}</b>
              </div>
              {st.rezervirano.map((x) => (
                <div key={x.id} className="meta sd-pod">{x.nalog_broj} · GB {x.gb} · {broj(x.kolicina)} {x.jmj} · {dan(x.stiglo_kad)}</div>
              ))}
              {poruka && <div className="meta" style={{ color: '#1f8a5b' }}>✓ {poruka}</div>}
              {vecOvdje ? <div className="meta">{t('StanjeDijela.vecNaOvom')}</div> : premalo ? (
                <button className="btn mali" disabled={radi} onClick={naruci}>🛒 {t('StanjeDijela.naruci', { n: broj(treba) })}</button>
              ) : <div className="meta" style={{ color: '#1f8a5b' }}>✓ {t('StanjeDijela.dovoljno')}</div>}
            </>
          )}
        </div>
      )}
    </div>
  )
}
