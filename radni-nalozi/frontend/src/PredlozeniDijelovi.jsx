import { useRef, useState } from 'react'
import { api, medijUrl } from './api'
import { Spinner } from './ui'
import { useT } from './i18n'
import { hrDatum } from './pregledi'

// 🔩 Predloženi dijelovi po operaciji na RADNOM NALOGU (Toni 08.12.2026.) — samo ured /
// poslovođa / skladište; mehaničarska stranica se NE mijenja. Klik na dio pokaže stanje u
// skladištu (Apross), policu (inventura), je li već naručen i je li stigao dio rezerviran za
// drugi nalog. Nema ga ili ga je premalo → „Naruči" (postojeći tok: dio za naručiti na nalogu).
// Tok dijelova 15.12.2026.: ima ga na stanju → „Izdaj sa skladišta" (čeka potvrdu skladištara);
// na popis za narudžbu ide samo razlika. Dio skuplji od 50 € traži sliku.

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
  const [fotke, setFotke] = useState([])
  const [slanjeSlike, setSlanjeSlike] = useState(false)
  const fileRef = useRef(null)
  if (!ops.length) return null

  const ucitaj = (id) => {
    if (op === id) { setOp(null); return }
    setOp(id); setLista(null); setDio(null); setPoruka('')
    api.prijedloziNarudzbe({ operacija_id: id })
      .then((l) => setLista(Array.isArray(l) ? l : []))
      .catch((e) => { setLista([]); naGresku(e.message) })
  }
  const stanje = (d) => api.stanjeDijela({ sifra: d.sifra, kataloski: d.kataloski, naziv: d.naziv, nalog_id: nalog.id, kolicina: d.kolicina || 1 })
    .then(setSt).catch((e) => naGresku(e.message))
  const otvori = (d) => {
    if (dio === d) { setDio(null); return }
    setDio(d); setSt(null); setPoruka(''); setFotke([]); stanje(d)
  }
  const dodajSliku = async (e) => {
    const files = Array.from(e.target.files || [])
    if (fileRef.current) fileRef.current.value = ''
    if (!files.length) return
    setSlanjeSlike(true)
    try {
      for (const f of files) {
        const fd = new FormData(); fd.append('slika', f)
        const r = await api.narudzbaFoto(fd)
        if (r && r.foto) setFotke((p) => [...p, r.foto])
      }
    } catch (err) { naGresku(err.message) }
    setSlanjeSlike(false)
  }
  // saSkl = koliko izdati sa skladišta; ostatak (ako ga ima) ide na popis za narudžbu.
  const naruci = async (saSkl = 0) => {
    setRadi(true)
    try {
      await api.dodajNarudzbu(nalog.id, { naziv: dio.naziv, kataloski: dio.kataloski || null,
        kolicina: dio.kolicina || 1, jmj: dio.jmj || 'kom', fotografije: fotke,
        sifra: (st && st.sifra) || dio.sifra || null, sa_skladista: saSkl > 0 ? saSkl : null })
      setPoruka(saSkl > 0 ? t('Tok.upisanoIzdati', { n: `${broj(saSkl)} ${dio.jmj || 'kom'}` }) : t('StanjeDijela.naruceno', { n: dio.naziv }))
      setFotke([])
      onNaruceno && onNaruceno()
      await stanje(dio)
    } catch (e) { naGresku(e.message) }
    setRadi(false)
  }

  const treba = dio?.kolicina || 1
  const ukupno = st?.ukupno ?? null
  const vecOvdje = (st?.naruceno || []).some((x) => x.ovaj_nalog)
  const saSkl = st?.sa_skladista || 0          // koliko se može izdati sa skladišta
  const zaNaruciti = st ? (st.naruciti ?? treba) : treba
  const fotoFali = !!(st && st.slika_obavezna && fotke.length === 0)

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
                <div key={x.id} className="meta sd-pod">{x.nalog_broj} · GB {x.gb} · {broj(x.kolicina)} {x.jmj} · {dan(x.stiglo_kad || x.trazeno)}</div>
              ))}
              {st.cijena != null && (
                <div className="sd-red"><span>{t('Tok.cijena', { c: broj(st.cijena), jmj: dio.jmj || 'kom' })}</span><b /></div>
              )}
              {poruka && <div className="meta" style={{ color: '#1f8a5b' }}>✓ {poruka}</div>}
              {vecOvdje ? <div className="meta">{t('Tok.vecNaNalogu')}</div> : (
                <>
                  {saSkl > 0 && zaNaruciti <= 0 && <div className="meta" style={{ color: '#1f8a5b' }}>✓ {t('StanjeDijela.dovoljno')}</div>}
                  {saSkl > 0 && zaNaruciti > 0 && <div className="meta">{t('Tok.samoRazlika', { n: broj(zaNaruciti), jmj: dio.jmj || 'kom' })}</div>}
                  {st.slika_obavezna && (
                    <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', margin: '6px 0' }}>
                      <input ref={fileRef} type="file" accept="image/*" capture="environment" multiple onChange={dodajSliku} style={{ display: 'none' }} />
                      <button className="btn sekund mali" type="button" disabled={slanjeSlike} onClick={() => fileRef.current && fileRef.current.click()}>{slanjeSlike ? '…' : t('Tok.poslikaj')}</button>
                      {fotke.map((f, i) => <img key={i} src={medijUrl(f)} alt="" style={{ width: 40, height: 40, objectFit: 'cover', borderRadius: 6, border: '1px solid var(--line, #ddd)' }} />)}
                      {fotoFali && <span className="meta" style={{ color: 'var(--narancasta, #b45309)', fontWeight: 700 }}>{t(st.slika_razlog === 'skupo' ? 'Tok.slikaSkupo' : 'Tok.slikaNepoznato', { p: st.slika_prag })}</span>}
                    </div>
                  )}
                  <div className="btn-red" style={{ flexWrap: 'wrap' }}>
                    {saSkl > 0 && (
                      <button className="btn mali" disabled={radi || fotoFali} onClick={() => naruci(saSkl)}>
                        {zaNaruciti > 0 ? t('Tok.btnIzdajNaruci', { a: broj(saSkl), b: broj(zaNaruciti) }) : t('Tok.btnIzdaj', { n: broj(saSkl) })}
                      </button>
                    )}
                    {saSkl <= 0 && (
                      <button className="btn mali" disabled={radi || fotoFali} onClick={() => naruci(0)}>🛒 {t('StanjeDijela.naruci', { n: broj(treba) })}</button>
                    )}
                  </div>
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  )
}
