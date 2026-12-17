import { useEffect, useMemo, useRef, useState } from 'react'
import { api, medijUrl } from './api'
import { Spinner } from './ui'
import { useT } from './i18n'
import { hrDatum } from './pregledi'

// 🔩 Predloženi dijelovi za POSAO na radnom nalogu — ulaz u naručivanje (Toni 17.12.2026.).
// Vide ih samo skladištar / poslovođa / voditelj; mehaničarska stranica se NE mijenja.
// Čim nalog ima posao, program sam pokaže dijelove koji su išli uz isti ili sličan posao
// (isti kamion › isti model › slični poslovi) i uz svaki odmah stanje iz Aprossa:
//   ✅ na stanju: N → „📦 Uzmi sa skladišta" = izdatnica na ovaj nalog (ništa se ne naručuje)
//   nema           → „🛒 Naruči" = dio ide na popis „Za naručiti" s GB-om naloga i poslom
// Dio skuplji od 50 € traži sliku samo kad se naručuje. Klik na naziv = police, već naručeno,
// rezervirano za druge naloge.

const broj = (x) => (x == null ? '—' : Number.isInteger(x) ? String(x) : String(Math.round(x * 100) / 100).replace('.', ','))
const cij = (x) => Number(x).toFixed(2).replace('.', ',')
const dan = (s) => (s ? hrDatum(String(s).slice(0, 10)) : '')
const cisti = (s) => String(s || '').replace(/\s*\[naručen dio:[^\]]*\]\s*/gi, ' ').trim()

export default function PredlozeniDijelovi({ nalog, naGresku, onNaruceno }) {
  const { t } = useT()
  // Poslovi koji još nisu gotovi: svaki otvoreni zadatak, ili operacija bez zadataka.
  const poslovi = useMemo(() => {
    const out = []
    for (const o of nalog.operacije || []) {
      const zad = o.zadaci || []
      if (!zad.length) out.push({ k: 'o' + o.id, operacija_id: o.id, naziv: o.kategorija })
      for (const z of zad) {
        if (!z.gotovo) out.push({ k: 'z' + z.id, zadatak_id: z.id, naziv: [o.kategorija, cisti(z.opis)].filter(Boolean).join(' — ') })
      }
    }
    return out
  }, [nalog])
  const kljucevi = poslovi.map((p) => p.k).join(',')

  const [posao, setPosao] = useState(null)       // ključ odabranog posla
  const [lista, setLista] = useState(null)
  const [sAi, setSAi] = useState(false)
  const [kol, setKol] = useState({})             // {index: upisana količina}
  const [otvoren, setOtvoren] = useState(null)   // index dijela s otvorenim detaljima
  const [st, setSt] = useState(null)             // detalji otvorenog dijela
  const [radi, setRadi] = useState(false)
  const [poruka, setPoruka] = useState('')
  const [fotke, setFotke] = useState([])
  const [slanjeSlike, setSlanjeSlike] = useState(false)
  const fileRef = useRef(null)
  const br = useRef(0)
  const vidjeni = useRef(null)

  const ucitaj = (p, ai, tiho = false) => {
    const moj = ++br.current
    if (!tiho) { setLista(null); setKol({}); setOtvoren(null); setSt(null); setFotke([]) }
    setSAi(ai)
    api.prijedloziNarudzbe({ zadatak_id: p.zadatak_id, operacija_id: p.operacija_id, stanje: 1, nalog_id: nalog.id, ai: ai ? 1 : 0 })
      .then((l) => { if (moj === br.current) setLista(Array.isArray(l) ? l : []) })
      .catch((e) => { if (moj === br.current) { setLista([]); naGresku(e.message) } })
  }
  const odaberi = (p, ai) => { setPosao(p.k); setPoruka(''); ucitaj(p, ai) }

  // Čim se upiše posao (ili otvori nalog), prijedlozi se pokažu sami — bez klika.
  useEffect(() => {
    const stari = vidjeni.current
    vidjeni.current = new Set(poslovi.map((p) => p.k))
    if (!poslovi.length) { setPosao(null); setLista(null); return }
    const novi = stari ? poslovi.filter((p) => !stari.has(p.k)) : []
    const trenutni = poslovi.find((p) => p.k === posao)
    if (novi.length) odaberi(novi[novi.length - 1], false)
    else if (!trenutni) odaberi(poslovi[0], false)
  }, [kljucevi])   // eslint-disable-line react-hooks/exhaustive-deps

  if (!poslovi.length || nalog.status === 'zatvoren') return null
  const odabran = poslovi.find((p) => p.k === posao) || null
  const gb = nalog.vozilo?.gb || ''

  const kolicina = (d, i) => { const k = Number(kol[i]); return k > 0 ? k : (d.kolicina || 1) }
  // Podjela tražene količine: koliko se može uzeti sa skladišta, koliko ostaje za naručiti.
  const podjela = (d, i) => {
    const treba = kolicina(d, i)
    const sa = d.sifra ? Math.min(Math.max(0, d.st?.slobodno || 0), treba) : 0
    return { treba, sa, nar: Math.round((treba - sa) * 10000) / 10000 }
  }
  const trebaSliku = (d, i, narucujeSe) => !!(d.st?.slika_obavezna && narucujeSe && !(otvoren === i && fotke.length > 0))

  const detalji = (i, d) => {
    if (otvoren === i) { setOtvoren(null); return }
    setOtvoren(i); setSt(null); setFotke([])
    api.stanjeDijela({ sifra: d.sifra, kataloski: d.kataloski, naziv: d.naziv, nalog_id: nalog.id, kolicina: kolicina(d, i) })
      .then(setSt).catch((e) => naGresku(e.message))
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
  // uzmi = true: što ima ide odmah kao izdatnica na nalog, ostatak (ako ga ima) na popis za naručiti.
  const izvrsi = async (d, i, uzmi) => {
    const { treba, sa, nar } = podjela(d, i)
    const saSkl = uzmi ? sa : 0
    const narucujeSe = uzmi ? nar > 0 : true
    if (trebaSliku(d, i, narucujeSe)) { if (otvoren !== i) detalji(i, d); return }
    setRadi(true)
    try {
      await api.dodajNarudzbu(nalog.id, { naziv: d.naziv, kataloski: d.kataloski || null, kolicina: treba, jmj: d.jmj || 'kom',
        fotografije: otvoren === i ? fotke : [], sifra: d.sifra || null, sa_skladista: saSkl > 0 ? saSkl : null, uzmi: saSkl > 0,
        zadatak_id: odabran?.zadatak_id || null })
      const jm = d.jmj || 'kom'
      const dijelovi = []
      if (saSkl > 0) dijelovi.push(t('StanjeDijela.uzetoPoruka', { n: `${d.naziv} · ${broj(saSkl)} ${jm}` }))
      if (treba - saSkl > 0) dijelovi.push(t('StanjeDijela.naruceno', { n: `${d.naziv} · ${broj(treba - saSkl)} ${jm}` }))
      setPoruka(dijelovi.join(' '))
      setOtvoren(null); setSt(null); setFotke([])
      onNaruceno && onNaruceno()
      if (odabran) ucitaj(odabran, sAi, true)
    } catch (e) { naGresku(e.message) }
    setRadi(false)
  }

  return (
    <div className="karta sd-blok no-print">
      <div className="sekcija-naslov" style={{ marginTop: 0 }}>🔩 {t('StanjeDijela.naslov')}{gb ? ` · GB ${gb}` : ''}</div>
      <div className="btn-red" style={{ flexWrap: 'wrap' }}>
        {poslovi.map((p) => (
          <button key={p.k} className={'btn mali pd-posao' + (posao === p.k ? '' : ' sekund')} title={p.naziv} onClick={() => odaberi(p, true)}>
            {p.naziv}
          </button>
        ))}
      </div>
      {odabran && lista === null && <Spinner />}
      {odabran && lista && lista.length === 0 && <p className="meta" style={{ margin: 0 }}>{t('StanjeDijela.nema')}</p>}
      {odabran && lista && lista.length > 0 && (
        <>
          <p className="meta" style={{ margin: 0 }}>{t('StanjeDijela.opis')}</p>
          <div className="pd-lista">
            {lista.map((d, i) => {
              const s = d.st || {}
              const { treba, sa, nar } = podjela(d, i)
              const jm = d.jmj || 'kom'
              const ima = sa > 0
              const nepoznato = !d.st || (s.slobodno == null && !s.apross)
              return (
                <div key={i} className={'pd-dio' + (ima ? ' pd-ima' : '') + (otvoren === i ? ' sd-odabran' : '')}>
                  <button type="button" className="pd-gl" onClick={() => detalji(i, d)} title={t('StanjeDijela.detalji')}>
                    <b>{d.naziv}</b>
                    <span className="meta">{[d.sifra ? `#${d.sifra}` : '', d.kataloski, d.dobavljac, d.cijena != null ? `${cij(d.cijena)} €` : '',
                      d.izvor === 'ai' ? t('StanjeDijela.aiPrijedlog') : d.izvor === 'gb' ? t('StanjeDijela.isto') : ''].filter(Boolean).join(' · ')}</span>
                  </button>
                  <div className="pd-st">
                    <span className={ima ? 'pd-zeleno' : 'meta'}>
                      {ima ? t('StanjeDijela.imaNaStanju', { n: `${broj(s.slobodno)} ${jm}` })
                        : nepoznato ? t('StanjeDijela.stanjeNepoznato') : t('StanjeDijela.nemaNaStanju')}
                      {s.uzeto > 0 ? ` · ${t('StanjeDijela.uzetoNaNalog', { n: broj(s.uzeto) })}` : ''}
                    </span>
                    {s.vec ? <span className="meta">{t('StanjeDijela.vecNaNalogu')}</span> : (
                      <span className="pd-radnje">
                        <input type="number" min="0" step="any" className="pd-kol" aria-label={t('StanjeDijela.kol')}
                          value={kol[i] ?? String(d.kolicina || 1)} onChange={(e) => setKol((k) => ({ ...k, [i]: e.target.value }))} />
                        {ima ? (
                          <button className={'btn mali pd-uzmi' + (s.uzeto > 0 ? ' sekund' : '')} disabled={radi} onClick={() => izvrsi(d, i, true)}>
                            {nar > 0 ? t('StanjeDijela.uzmiNaruci', { a: broj(sa), b: broj(nar) })
                              : t(s.uzeto > 0 ? 'StanjeDijela.uzmiJos' : 'StanjeDijela.uzmi', { n: `${broj(sa)} ${jm}` })}
                          </button>
                        ) : (
                          <button className="btn sekund mali" disabled={radi} onClick={() => izvrsi(d, i, false)}>🛒 {t('StanjeDijela.naruci', { n: `${broj(treba)} ${jm}` })}</button>
                        )}
                      </span>
                    )}
                  </div>
                  {otvoren === i && (
                    <div className="sd-stanje">
                      {st === null ? <Spinner /> : (
                        <>
                          <div className="sd-red">
                            <span>{t('StanjeDijela.naStanju')}</span>
                            <b>{st.stanje != null ? `${broj(st.stanje)} ${jm}`
                              : st.ukupno != null ? t('StanjeDijela.poInventuri', { n: broj(st.ukupno) })
                              : st.apross ? t('StanjeDijela.nemaSifre') : t('StanjeDijela.bezAprossa')}</b>
                          </div>
                          {st.skladista.length > 1 && st.skladista.map((x, j) => (
                            <div key={j} className="sd-red meta"><span>· {x.naziv}</span><span>{broj(x.stanje)}</span></div>
                          ))}
                          {st.izdano_ceka > 0 && (
                            <div className="sd-red meta"><span>{t('StanjeDijela.izdanoCeka')}</span><span>−{broj(st.izdano_ceka)}</span></div>
                          )}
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
                          {!s.vec && s.slika_obavezna && (ima ? nar > 0 : true) && (
                            <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap', margin: '6px 0' }}>
                              <input ref={fileRef} type="file" accept="image/*" capture="environment" multiple onChange={dodajSliku} style={{ display: 'none' }} />
                              <button className="btn sekund mali" type="button" disabled={slanjeSlike} onClick={() => fileRef.current && fileRef.current.click()}>{slanjeSlike ? '…' : t('Tok.poslikaj')}</button>
                              {fotke.map((f, j) => <img key={j} src={medijUrl(f)} alt="" style={{ width: 40, height: 40, objectFit: 'cover', borderRadius: 6, border: '1px solid var(--line, #ddd)' }} />)}
                              {fotke.length === 0 && <span className="meta" style={{ color: 'var(--narancasta, #b45309)', fontWeight: 700 }}>{t(s.slika_razlog === 'skupo' ? 'Tok.slikaSkupo' : 'Tok.slikaNepoznato', { p: s.slika_prag })}</span>}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
          <p className="meta" style={{ margin: 0 }}>{t('StanjeDijela.objasnjenje', { gb })}</p>
        </>
      )}
      {odabran && lista && !sAi && lista.length < 3 && (
        <div><button className="btn sekund mali" onClick={() => ucitaj(odabran, true)}>{t('StanjeDijela.josPrijedloga')}</button></div>
      )}
      {poruka && <div className="meta" style={{ color: 'var(--zelena, #1f8a5b)' }}>✓ {poruka}</div>}
    </div>
  )
}
