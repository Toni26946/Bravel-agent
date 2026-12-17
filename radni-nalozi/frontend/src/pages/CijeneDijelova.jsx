// Skladište → Cijene dijelova (08.12.2026.): povijest nabavnih cijena iz primki + uvezeni
// cjenici, usporedba dobavljača (Ciak naspram ostalih), spajanje zamjenskih brojeva, Excel.
import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'

const eur = (n) => (n == null ? '–' : Number(n).toLocaleString('hr-HR', { minimumFractionDigits: 2, maximumFractionDigits: 2 }) + ' €')
const dat = (s) => (s ? `${s.slice(8, 10)}.${s.slice(5, 7)}.${s.slice(0, 4)}` : '')
const posto = (p) => (p == null ? '' : `${p > 0 ? '+' : ''}${p.toLocaleString('hr-HR')} %`)

function spremiBlob(blob, naziv) {
  const url = URL.createObjectURL(blob)
  const a = document.createElement('a')
  a.href = url; a.download = naziv
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 1000)
}

export default function CijeneDijelova() {
  const { t } = useT()
  const [kartica, setKartica] = useState('dijelovi')
  const [greska, setGreska] = useState('')
  return (
    <Layout naslov={t('Cijene.naslov')} siroko>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('Cijene.uvod')}</p>
      <p className="cij-povjerljivo">{t('Cijene.povjerljivo')}</p>
      <div className="cij-kartice">
        {['dijelovi', 'dobavljaci', 'cjenici'].map((k) => (
          <button key={k} type="button" className={'btn mali' + (kartica === k ? '' : ' sekund')} onClick={() => setKartica(k)}>
            {t('Cijene.' + k)}
          </button>
        ))}
      </div>
      {greska && <div className="greska">{greska}</div>}
      {kartica === 'dijelovi' && <Dijelovi t={t} setGreska={setGreska} />}
      {kartica === 'dobavljaci' && <Dobavljaci t={t} setGreska={setGreska} />}
      {kartica === 'cjenici' && <Cjenici t={t} setGreska={setGreska} />}
    </Layout>
  )
}

function Dijelovi({ t, setGreska }) {
  const [q, setQ] = useState('')
  const [lista, setLista] = useState(null)
  const [samoCiak, setSamoCiak] = useState(false)
  const [samoVise, setSamoVise] = useState(false)
  const [otvoren, setOtvoren] = useState(null)
  const timer = useRef(null)

  const ucitaj = (upit) => api.cijeneDijelovi(upit).then((l) => { setLista(l); setGreska('') }).catch((e) => setGreska(e.message))
  useEffect(() => {
    clearTimeout(timer.current)
    timer.current = setTimeout(() => ucitaj(q.trim()), q ? 350 : 0)
    return () => clearTimeout(timer.current)
  }, [q])

  const izvoz = async () => {
    try { spremiBlob(await api.preuzmiCijeneExcel(q.trim()), 'cijene-dijelova.xlsx') } catch (e) { setGreska(e.message) }
  }

  let vidljivi = lista || []
  if (samoCiak) vidljivi = vidljivi.filter((d) => d.ciak && d.ciak.posto > 0)
  if (samoVise) vidljivi = vidljivi.filter((d) => d.dobavljaca >= 2)

  return (
    <>
      <div className="cij-filteri">
        <input className="cij-trazi" value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Cijene.trazi')} />
        <label className="pos-toggle"><input type="checkbox" checked={samoCiak} onChange={(e) => setSamoCiak(e.target.checked)} />{t('Cijene.samoCiak')}</label>
        <label className="pos-toggle"><input type="checkbox" checked={samoVise} onChange={(e) => setSamoVise(e.target.checked)} />{t('Cijene.samoVise')}</label>
        <button type="button" className="btn sekund mali" onClick={izvoz}>{t('Cijene.excel')}</button>
      </div>
      {lista === null ? <Spinner /> : (
        <>
          <p className="meta">{t('Cijene.brojDijelova', { n: vidljivi.length })}</p>
          {vidljivi.length === 0 && <p className="meta">{t('Cijene.nema')}</p>}
          {vidljivi.map((d) => (
            <div key={d.kljuc} className={'cij-dio' + (d.ciak && d.ciak.posto > 0 ? ' cij-skuplji' : '')}>
              <button type="button" className="cij-dio-glava" onClick={() => setOtvoren(otvoren === d.kljuc ? null : d.kljuc)}>
                <span className="cij-naziv">{d.naziv}</span>
                {d.kat && <span className="cij-kat">{d.kat}</span>}
                {d.brand && <span className="cij-brand">{d.brand}</span>}
                <span className="cij-meta">
                  {t('Cijene.kupnji', { n: d.kupnji })}
                  {d.zadnja != null && ` · ${t('Cijene.zadnja', { c: eur(d.zadnja) })}`}
                  {d.najniza != null && ` · ${t('Cijene.najniza', { c: eur(d.najniza), d: d.najniza_dobavljac })}`}
                  {d.prosjek != null && ` · ${t('Cijene.prosjek', { c: eur(d.prosjek) })}`}
                  {d.trend != null && d.trend !== 0 && ` · ${t('Cijene.trend', { p: posto(d.trend) })}`}
                  {d.dobavljaca >= 2 && ` · ${t('Cijene.dobavljacaN', { n: d.dobavljaca })}`}
                  {d.gb.length > 0 && ` · GB ${d.gb.slice(0, 5).join(', ')}${d.gb.length > 5 ? '…' : ''}`}
                </span>
                {d.ciak && d.ciak.posto > 0 && (
                  <span className="cij-znak cij-znak-crveno">
                    {d.ciak.procjena ? '≈ ' : ''}{t('Cijene.ciakSkuplji', { p: d.ciak.posto.toLocaleString('hr-HR'), c: eur(d.ciak.ciak), d: d.ciak.drugi_dobavljac, o: eur(d.ciak.drugi) })}
                    {d.ciak.procjena ? ` · ${t('Cijene.procjena')}` : ''}
                  </span>
                )}
                {d.ciljna != null && d.dobavljaca >= 2 && (
                  <span className="cij-znak cij-znak-cilj">
                    {t('Cijene.ciljna', { c: (d.ciljna_procjena ? '≈ ' : '') + eur(d.ciljna), d: d.ciljna_dobavljac, t: dat(d.ciljna_datum) })}
                  </span>
                )}
                {d.ciak && d.ciak.posto <= 0 && <span className="cij-znak cij-znak-zeleno">{t('Cijene.ciakJeftiniji')}</span>}
                {d.iz_cjenika && <span className="cij-znak">{t('Cijene.izCjenika')}</span>}
              </button>
              {otvoren === d.kljuc && <Detalj kljuc={d.kljuc} t={t} setGreska={setGreska} osvjezi={() => ucitaj(q.trim())} />}
            </div>
          ))}
        </>
      )}
    </>
  )
}

function Detalj({ kljuc, t, setGreska, osvjezi }) {
  const [d, setD] = useState(null)
  const [drugi, setDrugi] = useState('')
  const ucitaj = () => api.cijenaDio(kljuc).then(setD).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [kljuc])

  const spoji = async (e) => {
    e.preventDefault()
    const b = drugi.toUpperCase().replace(/[^0-9A-Z]/g, '')
    if (!b) return
    try { await api.cijeneSpoji(kljuc, 'K:' + b); setDrugi(''); await ucitaj(); osvjezi() } catch (err) { setGreska(err.message) }
  }
  const razdvoji = async () => {
    try { await api.cijeneRazdvoji(kljuc); await ucitaj(); osvjezi() } catch (err) { setGreska(err.message) }
  }

  if (!d) return <div className="cij-detalj"><span className="meta">{t('Cijene.ucitavam')}</span></div>
  const katClanovi = d.clanovi.filter((k) => k.startsWith('K:'))
  return (
    <div className="cij-detalj">
      <div className="cij-podnaslov">{t('Cijene.poDobavljacu')}</div>
      <div className="cij-tablica-omot">
        <table className="cij-tablica">
          <thead><tr>
            <th>{t('Cijene.stDobavljac')}</th><th>{t('Cijene.stTekuca')}</th><th>{t('Cijene.stZadnja')}</th>
            <th>{t('Cijene.stNajniza')}</th><th>{t('Cijene.stKupnji')}</th><th>{t('Cijene.stCjenik')}</th>
          </tr></thead>
          <tbody>
            {d.dobavljaci.map((x) => (
              <tr key={x.kljuc} className={x.tekuca != null && x.tekuca === d.najniza ? 'cij-najbolji' : ''}>
                <td>{x.ciak ? <strong>{x.dobavljac}</strong> : x.dobavljac}</td>
                <td>{x.procjena ? '≈ ' : ''}{eur(x.tekuca)}</td>
                <td>{x.zadnja != null ? `${eur(x.zadnja)} · ${dat(x.zadnji_datum)}` : '–'}</td>
                <td>{eur(x.najniza)}</td>
                <td>{x.kupnji}</td>
                <td>{x.cjenik != null ? eur(x.cjenik) : '–'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="cij-podnaslov">{t('Cijene.povijest')}</div>
      {d.povijest.map((z, i) => (
        <div key={i} className="cij-povijest-red">
          <span className="cij-pdatum">{dat(z.datum)}</span>
          <span className="cij-pdob">{z.dobavljac}</span>
          <span className="cij-pcij">{z.procjena ? '≈ ' : ''}{eur(z.cijena)}</span>
          <span className="meta">
            {z.izvor === 'cjenik' ? `📄 ${t('Cijene.stCjenik')}${z.izvor_datoteka ? ' · ' + z.izvor_datoteka : ''}`
              : z.izvor === 'nabava' ? `📊 ${t('Cijene.izApross', { v: eur(z.vrijednost) })}${z.procjena ? ' · ' + t('Cijene.procjenaKol', { n: z.kolicina }) : ''}`
              : `${(z.kolicina ?? '').toLocaleString('hr-HR')} ${z.jedinica || t('Cijene.kom')}`}
            {z.rabat != null && ` · ${t('Cijene.rabat', { r: z.rabat })}`}
            {z.kat && ` · ${z.kat}`}
            {z.broj_otpremnice && ` · ${t('Cijene.otpremnica', { b: z.broj_otpremnice })}`}
            {z.gb && z.gb.length > 0 && ` · GB ${z.gb.join(', ')}`}
          </span>
          {(z.nalozi || []).map((n) => <Link key={n.id} to={`/nalozi/${n.id}`} className="cij-nalog">📋 {n.broj || n.id}</Link>)}
        </div>
      ))}
      <form className="cij-spoji" onSubmit={spoji}>
        <div className="cij-podnaslov">{t('Cijene.spojiNaslov')}</div>
        <p className="meta" style={{ margin: '2px 0 6px' }}>{t('Cijene.spojiUputa')}</p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
          <input value={drugi} onChange={(e) => setDrugi(e.target.value)} placeholder={t('Cijene.npr')} style={{ flex: '1 1 160px' }} />
          <button className="btn mali" type="submit" disabled={!drugi.trim()}>{t('Cijene.spojiGumb')}</button>
          {katClanovi.length > 1 && <button className="btn sekund mali" type="button" onClick={razdvoji}>{t('Cijene.razdvoji')}</button>}
        </div>
        {katClanovi.length > 1 && <p className="meta">{t('Cijene.spojeno', { n: katClanovi.length })}: {katClanovi.map((k) => k.slice(2)).join(', ')}</p>}
      </form>
    </div>
  )
}

function Dobavljaci({ t, setGreska }) {
  const [lista, setLista] = useState(null)
  useEffect(() => { api.cijeneDobavljaci().then(setLista).catch((e) => setGreska(e.message)) }, [])
  if (lista === null) return <Spinner />
  return lista.map((a) => (
    <div key={a.kljuc} className={'cij-dob' + (a.ciak ? ' cij-dob-ciak' : '')}>
      <div className="cij-dob-glava"><strong>{a.dobavljac}</strong><span>{t('Cijene.dUkupno', { c: eur(a.ukupno) })}</span></div>
      <div className="meta">
        {t('Cijene.dStavki', { n: a.stavki, d: a.dijelova })}
        {a.usporedivih > 0 && ` · ${t('Cijene.dNajjeftiniji', { n: a.najjeftiniji, u: a.usporedivih })}`}
        {a.prosjecno_skuplji != null && ` · ${t('Cijene.dSkuplji', { p: a.prosjecno_skuplji.toLocaleString('hr-HR') })}`}
        {a.cjenik_stavki > 0 && ` · ${t('Cijene.dCjenik', { n: a.cjenik_stavki })}`}
        {a.zadnja_kupnja && ` · ${t('Cijene.dZadnja', { d: dat(a.zadnja_kupnja) })}`}
      </div>
    </div>
  ))
}

function Cjenici({ t, setGreska }) {
  const [lista, setLista] = useState(null)
  const [dobavljaci, setDobavljaci] = useState([])
  const [dob, setDob] = useState('')
  const [vrijedi, setVrijedi] = useState('')
  const [dat_, setDat] = useState(null)
  const [radi, setRadi] = useState(false)
  const [poruka, setPoruka] = useState('')
  const inputRef = useRef(null)

  const ucitaj = () => api.cjenici().then(setLista).catch((e) => setGreska(e.message))
  useEffect(() => {
    ucitaj()
    api.cijeneDobavljaci().then((l) => setDobavljaci(l.map((a) => a.dobavljac))).catch(() => {})
  }, [])

  const javi = (r) => {
    if (!r.stavki) { setPoruka(t('Cijene.nistaUvezeno')); return }
    if (r.vrsta === 'povijest') {
      setPoruka(t('Cijene.uvezenoPovijest', { n: r.stavki, d: r.dobavljaca, od: dat(r.od), do: dat(r.do) })
        + (r.novo != null ? ' ' + t('Cijene.spojeno', { n: r.novo, d: r.dopunjeno, i: r.isto }) : '')
        + (r.cijena_novih ? ' ' + t('Cijene.cijenaNovih', { n: r.cijena_novih }) : '')
        + (r.procjena ? ' ' + t('Cijene.bezKolicine', { n: r.procjena }) : ''))
      return
    }
    setPoruka(t('Cijene.uvezeno', { n: r.stavki, d: r.dobavljac }) + (r.preskoceno ? t('Cijene.preskoceno', { n: r.preskoceno }) : '') + (r.nepotpuno ? t('Cijene.nepotpuno') : ''))
  }

  const uvezi = async (e) => {
    e.preventDefault()
    if (!dat_) return
    setRadi(true); setPoruka(''); setGreska('')
    const fd = new FormData()
    fd.append('datoteka', dat_)
    fd.append('dobavljac', dob)
    fd.append('vrijedi_od', vrijedi ? vrijedi.split('-').reverse().join('.') : '')
    try {
      let r = await api.uveziCjenik(fd)
      if (r.posao_id) {
        setPoruka(t('Cijene.citam'))
        for (let i = 0; i < 200; i++) {
          await new Promise((ok) => setTimeout(ok, 3000))
          r = await api.cjenikPosao(r.posao_id)
          if (r.status !== 'radi') break
        }
        if (r.status === 'greska') throw new Error(r.kod === 'dobavljac' ? t('Cijene.upisiDobavljaca') : t('Cijene.greskaCitanja', { d: r.greska || '' }))
      }
      javi(r)
      setDat(null); if (inputRef.current) inputRef.current.value = ''
      ucitaj()
    } catch (err) { setPoruka(''); setGreska(err.message) } finally { setRadi(false) }
  }

  const obrisi = async (c) => {
    if (!window.confirm(t('Cijene.obrisiPitanje', { d: c.dobavljac || t('Cijene.povijestNabave'), n: c.stavki }))) return
    try { await api.obrisiCjenik(c.uvoz_id); ucitaj() } catch (err) { setGreska(err.message) }
  }

  return (
    <>
      <form className="karta cij-uvoz" onSubmit={uvezi}>
        <div className="cij-podnaslov">{t('Cijene.uvozNaslov')}</div>
        <p className="meta" style={{ marginTop: 2 }}>{t('Cijene.uvozUputa')}</p>
        <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
          <div style={{ flex: '2 1 200px' }}>
            <label style={{ marginTop: 0 }}>{t('Cijene.dobavljac')}</label>
            <input list="cij-dobavljaci" value={dob} onChange={(e) => setDob(e.target.value)} style={{ width: '100%' }} />
            <datalist id="cij-dobavljaci">{dobavljaci.map((d) => <option key={d} value={d} />)}</datalist>
          </div>
          <div style={{ flex: '1 1 140px' }}>
            <label style={{ marginTop: 0 }}>{t('Cijene.vrijediOd')}</label>
            <input type="date" value={vrijedi} onChange={(e) => setVrijedi(e.target.value)} style={{ width: '100%' }} />
          </div>
          <div style={{ flex: '2 1 220px' }}>
            <label style={{ marginTop: 0 }}>{t('Cijene.datoteka')}</label>
            <input ref={inputRef} type="file" accept=".xlsx,.xlsm,.xls,.csv,.txt,.pdf,.jpg,.jpeg,.png,.webp"
              onChange={(e) => setDat(e.target.files?.[0] || null)} style={{ width: '100%' }} />
          </div>
          <button className="btn" type="submit" disabled={radi || !dat_}>{radi ? '…' : t('Cijene.uvezi')}</button>
        </div>
        {poruka && <div className="uspjeh" style={{ marginTop: 8 }}>{poruka}</div>}
      </form>
      <div className="cij-podnaslov" style={{ marginTop: 14 }}>{t('Cijene.uvezeniCjenici')}</div>
      {lista === null ? <Spinner /> : lista.length === 0 ? <p className="meta">{t('Cijene.nemaCjenika')}</p> : lista.map((c) => (
        <div key={c.uvoz_id} className="cij-dob">
          <div className="cij-dob-glava">
            <strong>{c.vrsta === 'povijest' ? `📊 ${t('Cijene.povijestNabave')}` : c.dobavljac}</strong>
            <button type="button" className="btn sekund mali" onClick={() => obrisi(c)}>{t('Cijene.obrisi')}</button>
          </div>
          <div className="meta">{c.izvor ? c.izvor + ' · ' : ''}{t('Cijene.cjenikRed', { n: c.stavki, d: dat(c.uvezeno) })}
            {c.vrijedi_od ? ` · ${t('Cijene.vrijediOd')} ${dat(c.vrijedi_od)}` : ''}
            {c.vrsta === 'povijest' ? ` · ${t('Cijene.razdoblje', { od: dat(c.od), do: dat(c.do), d: c.dobavljaca })}` : ''}</div>
        </div>
      ))}
    </>
  )
}
