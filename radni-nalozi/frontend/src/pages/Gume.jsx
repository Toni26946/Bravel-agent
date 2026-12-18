import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import { hrDatum } from '../pregledi'
import { useAuth } from '../auth'
import GumeUzVozilo, { GumePostavke } from './GumeUzVozilo'

// 🛞 EVIDENCIJA GUMA (Toni 08.12.2026., traži tata — stiglo puno guma). Florijan zaprima i
// montira gume: svaka guma = jedan zapis (broj s bočnice). Brzi unos s mobitela: slike
// bočnica → AI pročita broj/dimenziju/marku → potvrdi → (neobavezno) klik na poziciju na shemi
// vozila. Vozilo se veže SAMO po GB-u. Mehaničarska stranica se ne dira.

const PRAZNA = { broj: '', dot: '', dimenzija: '', marka: '', model: '', protektirana: false, cijena: '', foto: '', gb: '', pozicija: '' }
const kratko = (b) => String(b || '').replace(/\s+/g, '').slice(-5)

// Oznaka pozicije: 1L, 2LV … → „1 L", „2 L van." (prevedeno)
function nazivPozicije(t, p) {
  if (!p) return ''
  if (p.startsWith('R')) return t('Gume.rezerva') + ' ' + p.slice(1)
  const m = /^(\d+)([LD])([VU]?)$/.exec(p)
  if (!m) return p
  return t('Gume.osovinaKratko', { n: m[1] }) + ' · ' + (m[2] === 'L' ? t('Gume.lijevo') : t('Gume.desno'))
    + (m[3] ? ' · ' + (m[3] === 'V' ? t('Gume.vanjska') : t('Gume.unutarnja')) : '')
}

// Shema vozila odozgo: naprijed gore; svaka osovina = red kotača (udvojene: vanjska + unutarnja).
export function ShemaGuma({ shema, gume = {}, odabrana, onKlik, malo = false }) {
  const { t } = useT()
  if (!shema) return null
  const kotac = (p) => {
    const g = gume[p]
    return (
      <button key={p} type="button" title={nazivPozicije(t, p) + (g ? ' · ' + g.broj : '')}
        className={'gm-kotac' + (g ? ' gm-zauzet' : '') + (odabrana === p ? ' gm-odabran' : '')}
        onClick={() => onKlik && onKlik(p, g)}>
        <span className="gm-kod">{p}</span>
        {!malo && <span className="gm-br">{g ? kratko(g.broj) : '+'}</span>}
      </button>
    )
  }
  return (
    <div className={'gm-shema' + (malo ? ' gm-malo' : '')}>
      <div className="gm-naprijed">▲ {t('Gume.naprijed')}</div>
      {shema.osovine.map((o, i) => {
        const n = i + 1
        const lijevo = o === 'T' ? [`${n}LV`, `${n}LU`] : [`${n}L`]
        const desno = o === 'T' ? [`${n}DU`, `${n}DV`] : [`${n}D`]
        return (
          <div key={n} className="gm-osovina">
            <div className="gm-strana">{lijevo.map(kotac)}</div>
            <div className="gm-os"><span>{n}</span></div>
            <div className="gm-strana">{desno.map(kotac)}</div>
          </div>
        )
      })}
      {shema.rezerve > 0 && (
        <div className="gm-rezerve">
          <span className="pv-meta">{t('Gume.rezerve')}</span>
          {Array.from({ length: shema.rezerve }, (_, i) => kotac(`R${i + 1}`))}
        </div>
      )}
    </div>
  )
}

function Status({ g }) {
  const { t } = useT()
  const boja = { skladiste: '#475569', vozilo: '#1f8a5b', protektiranje: '#b45309', otpis: '#b91c1c' }[g.status]
  return (
    <span className="gm-status" style={{ borderColor: boja, color: boja }}>
      {g.status === 'vozilo' ? `GB ${g.gb} · ${g.pozicija}` : t('Gume.st.' + g.status)}
    </span>
  )
}

// Voditelj i poslovođa vide sva vozila i smiju upisati i kad nisu uz vozilo; ostali (vulkanizer)
// rade samo na vozilima oko sebe — montaža i skidanje idu im isključivo kroz karticu Vozila.
const jePuni = (k) => ['voditelj', 'poslovodja'].includes(k?.uloga)

export default function Gume() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const [sp, setSp] = useSearchParams()
  const [pogled, setPogled] = useState('vozila')
  const prebaci = (p) => { setPogled(p); if (p !== 'vozila') setSp({}, { replace: true }) }
  const tabovi = ['vozila', 'popis', 'unos', ...(korisnik?.uloga === 'voditelj' ? ['postavke'] : [])]
  return (
    <Layout naslov={t('Gume.naslov')} siroko={pogled === 'vozila'}>
      <div className="gm-tabovi">
        {tabovi.map((p) => (
          <button key={p} className={'btn mali' + (pogled === p ? '' : ' sekund')} onClick={() => prebaci(p)}>
            {t('Gume.tab.' + p)}
          </button>
        ))}
      </div>
      {pogled === 'vozila' && <GumeUzVozilo pocetniGb={sp.get('gb') || ''} />}
      {pogled === 'popis' && <Popis />}
      {pogled === 'unos' && <Unos gotovo={() => prebaci('popis')} />}
      {pogled === 'postavke' && <GumePostavke />}
    </Layout>
  )
}

// ── Popis ───────────────────────────────────────────────────────────────────
function Popis() {
  const { t } = useT()
  const [d, setD] = useState(null)
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('')
  const [otvorena, setOtvorena] = useState(null)
  const [greska, setGreska] = useState('')
  const ucitaj = () => api.gume({ q: q.trim(), status }).then((x) => { setD(x); setGreska('') }).catch((e) => setGreska(e.message))
  useEffect(() => { const id = setTimeout(ucitaj, 250); return () => clearTimeout(id) }, [q, status]) // eslint-disable-line react-hooks/exhaustive-deps
  const b = d?.brojilo || {}
  return (
    <>
      <p className="meta" style={{ marginTop: 0 }}>{t('Gume.opis')}</p>
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      <div className="pv-alati">
        <input className="pv-trazi" placeholder={t('Gume.trazi')} value={q} onChange={(e) => setQ(e.target.value)} />
        <select className="mu-filtar" value={status} onChange={(e) => setStatus(e.target.value)}>
          <option value="">{t('Gume.sve')}</option>
          {['skladiste', 'vozilo', 'protektiranje', 'otpis'].map((s) => (
            <option key={s} value={s}>{t('Gume.st.' + s)} ({b[s] || 0})</option>
          ))}
        </select>
        <span className="pv-brojilo">{d ? d.gume.length : ''}</span>
      </div>
      {d === null ? <Spinner /> : (
        <div className="gm-popis">
          {d.gume.map((g) => (
            <div key={g.id} className={'gm-kartica' + (otvorena === g.id ? ' gm-otvorena' : '')}>
              <div className="gm-red" onClick={() => setOtvorena(otvorena === g.id ? null : g.id)}>
                <div>
                  <div className="gm-broj">{g.broj}</div>
                  <div className="pv-meta">{[g.dimenzija, g.marka, g.model].filter(Boolean).join(' · ')}
                    {g.protektirana ? ' · ' + t('Gume.protektiranaN', { n: g.protektirana_puta || 1 }) : ''}</div>
                </div>
                <div style={{ textAlign: 'right' }}>
                  <Status g={g} />
                  {g.dubina_mm != null && <div className="pv-meta">{t('Gume.mm', { n: g.dubina_mm })}</div>}
                </div>
              </div>
              {otvorena === g.id && <Detalj id={g.id} promjena={ucitaj} zatvori={() => setOtvorena(null)} />}
            </div>
          ))}
          {!d.gume.length && <div className="pv-meta">{t('Gume.nema')}</div>}
        </div>
      )}
    </>
  )
}

// ── Detalj gume: povijest + radnje ─────────────────────────────────────────
function Detalj({ id, promjena, zatvori }) {
  const { t } = useT()
  const puni = jePuni(useAuth().korisnik)
  const [g, setG] = useState(null)
  const [radnja, setRadnja] = useState('')
  const [f, setF] = useState({ gb: '', pozicija: '', kamo: 'skladiste', razlog: '', dubina: '', km: '' })
  const [shema, setShema] = useState(null)
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)
  const ucitaj = () => api.guma(id).then(setG).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [id]) // eslint-disable-line react-hooks/exhaustive-deps

  const broj = (v) => (v === '' || v == null ? null : Number(String(v).replace(',', '.')))
  const izvrsi = async (fn) => {
    setRadi(true); setGreska('')
    try { await fn(); setRadnja(''); await ucitaj(); promjena && promjena() } catch (e) { setGreska(e.message) }
    setRadi(false)
  }
  const nadjiVozilo = (gb) => {
    setF({ ...f, gb, pozicija: '' })
    if (!gb.trim()) { setShema(null); return }
    api.gumeVozilo(gb.trim()).then(setShema).catch(() => setShema(null))
  }
  if (!g) return <div className="gm-detalj">{greska ? <div className="greska">{greska}</div> : <Spinner />}</div>

  return (
    <div className="gm-detalj">
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      <div className="pv-meta">
        {[g.dot && 'DOT ' + g.dot, g.dobavljac, g.cijena != null && g.cijena.toFixed(2) + ' €',
          g.datum_primke && hrDatum(g.datum_primke), g.primka_id && t('Gume.primkaBr', { n: g.primka_id })].filter(Boolean).join(' · ')}
        {g.otpis_razlog ? ' · ' + t('Gume.razlog') + ': ' + g.otpis_razlog : ''}
      </div>
      {g.foto && <a href={g.foto} target="_blank" rel="noreferrer"><img src={g.foto} alt="" className="gm-foto" /></a>}
      <div className="btn-red" style={{ flexWrap: 'wrap' }}>
        {puni && g.status !== 'otpis' && <button className="btn mali" onClick={() => setRadnja(radnja === 'montiraj' ? '' : 'montiraj')}>{t('Gume.montiraj')}</button>}
        {(puni || g.status !== 'vozilo') && <button className="btn mali sekund" onClick={() => setRadnja(radnja === 'skini' ? '' : 'skini')}>
          {g.status === 'vozilo' ? t('Gume.skini') : t('Gume.premjesti')}</button>}
        {(puni || g.status !== 'vozilo') && <button className="btn mali sekund" onClick={() => setRadnja(radnja === 'mjeri' ? '' : 'mjeri')}>{t('Gume.mjerenje')}</button>}
        <button className="btn mali sekund" disabled={radi} onClick={() => {
          if (!window.confirm(t('Gume.obrisiPotvrda', { b: g.broj }))) return
          setRadi(true)
          api.obrisiGumu(g.id).then(() => { promjena && promjena(); zatvori() })
            .catch((e) => { setGreska(e.message); setRadi(false) })
        }}>{t('Gume.obrisi')}</button>
      </div>

      {!puni && <div className="pv-meta">{t('Gume.radnjeNaVozilu')}</div>}
      {radnja === 'montiraj' && (
        <div className="gm-obrazac">
          <label>{t('Gume.gb')}<input value={f.gb} inputMode="numeric" onChange={(e) => nadjiVozilo(e.target.value)} /></label>
          {shema && !shema.postoji && <div className="pv-meta">{t('Gume.nemaVozila')}</div>}
          {shema?.postoji && <>
            <div className="pv-meta">{t('Gume.klikniPoziciju')}</div>
            <ShemaGuma shema={shema} gume={shema.gume} odabrana={f.pozicija} onKlik={(p) => setF({ ...f, pozicija: p })} />
          </>}
          <label>{t('Gume.dubina')}<input value={f.dubina} inputMode="decimal" onChange={(e) => setF({ ...f, dubina: e.target.value })} /></label>
          <button className="btn mali" disabled={radi || !f.pozicija} onClick={() => izvrsi(() =>
            api.montirajGumu(g.id, { gb: f.gb.trim(), pozicija: f.pozicija, dubina_mm: broj(f.dubina) }))}>
            {f.pozicija ? t('Gume.montirajNa', { p: nazivPozicije(t, f.pozicija) }) : t('Gume.odaberiPoziciju')}</button>
        </div>
      )}
      {radnja === 'skini' && (
        <div className="gm-obrazac">
          <label>{t('Gume.kamo')}
            <select value={f.kamo} onChange={(e) => setF({ ...f, kamo: e.target.value })}>
              {['skladiste', 'protektiranje', 'otpis'].map((s) => <option key={s} value={s}>{t('Gume.st.' + s)}</option>)}
            </select>
          </label>
          {f.kamo === 'otpis' && <label>{t('Gume.razlog')}<input value={f.razlog} onChange={(e) => setF({ ...f, razlog: e.target.value })} /></label>}
          <label>{t('Gume.dubina')}<input value={f.dubina} inputMode="decimal" onChange={(e) => setF({ ...f, dubina: e.target.value })} /></label>
          <button className="btn mali" disabled={radi} onClick={() => izvrsi(() =>
            api.skiniGumu(g.id, { kamo: f.kamo, razlog: f.razlog || null, dubina_mm: broj(f.dubina) }))}>{t('Gume.spremi')}</button>
        </div>
      )}
      {radnja === 'mjeri' && (
        <div className="gm-obrazac">
          <label>{t('Gume.dubina')}<input value={f.dubina} inputMode="decimal" onChange={(e) => setF({ ...f, dubina: e.target.value })} /></label>
          <label>{t('Gume.km')}<input value={f.km} inputMode="numeric" placeholder={t('Gume.kmIzRegistra')} onChange={(e) => setF({ ...f, km: e.target.value })} /></label>
          <button className="btn mali" disabled={radi || f.dubina === ''} onClick={() => izvrsi(() =>
            api.mjeriGumu(g.id, { dubina_mm: broj(f.dubina), km: broj(f.km) }))}>{t('Gume.spremi')}</button>
        </div>
      )}

      <div className="pv-ed-lbl" style={{ marginTop: 8 }}>{t('Gume.povijest')}</div>
      {g.povijest.map((x) => (
        <div key={x.id} className="pv-pov-red">
          <span className="pv-pov-kad">{hrDatum(String(x.kreiran).slice(0, 10))}</span>{' '}
          <b>{t('Gume.dog.' + x.vrsta)}</b>
          {x.gb ? ` · GB ${x.gb}${x.pozicija ? ' · ' + x.pozicija : ''}` : ''}
          {x.km != null ? ' · ' + t('Gume.kmN', { n: x.km.toLocaleString('hr-HR') }) : ''}
          {x.dubina_mm != null ? ' · ' + t('Gume.mm', { n: x.dubina_mm }) : ''}
          {x.napomena ? ' · ' + x.napomena : ''}
          <span className="pv-pov-tko">{x.autor ? ' · ' + x.autor : ''}</span>
        </div>
      ))}
    </div>
  )
}

// ── Unos (slike bočnica → AI, ili ručno; više guma odjednom) ───────────────
function Unos({ gotovo }) {
  const { t } = useT()
  const puni = jePuni(useAuth().korisnik)
  const [redci, setRedci] = useState([])
  const [zaj, setZaj] = useState({ dobavljac: '', datum_primke: '', cijena: '', primka_id: '', protektirana: false })
  const [primke, setPrimke] = useState([])
  const [cita, setCita] = useState(0)
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [sheme, setSheme] = useState({})        // gb → shema (za odabir pozicije)
  useEffect(() => { api.gumePrimke().then(setPrimke).catch(() => {}) }, [])

  const slike = async (datoteke) => {
    const lista = Array.from(datoteke || [])
    if (!lista.length) return
    setGreska(''); setPoruka(''); setCita((n) => n + lista.length)
    try {
      const fotke = []
      for (const f of lista) fotke.push((await api.gumaFoto(f)).foto)
      const r = await api.procitajGume(fotke)
      const novi = r.gume.map((x) => ({ ...PRAZNA, ...Object.fromEntries(Object.entries(x).filter(([, v]) => v != null)),
        protektirana: !!x.protektirana || zaj.protektirana, nijeProcitano: !!x.greska || !x.broj }))
      setRedci((s) => [...s, ...novi])
      if (!r.ai) setPoruka(t('Gume.bezAi'))
    } catch (e) { setGreska(e.message) }
    setCita((n) => Math.max(0, n - lista.length))
  }
  const promijeni = (i, k, v) => setRedci((s) => s.map((r, j) => (j === i ? { ...r, [k]: v } : r)))
  const vozilo = (i, gb) => {
    promijeni(i, 'gb', gb); promijeni(i, 'pozicija', '')
    const g = gb.trim()
    if (g && !sheme[g]) api.gumeVozilo(g).then((s) => setSheme((x) => ({ ...x, [g]: s }))).catch(() => {})
  }
  const broj = (v) => (v === '' || v == null ? null : Number(String(v).replace(',', '.')))
  const spremi = async () => {
    setRadi(true); setGreska(''); setPoruka('')
    try {
      const gume = redci.map((r) => ({
        broj: r.broj, dot: r.dot || null, dimenzija: r.dimenzija || null, marka: r.marka || null, model: r.model || null,
        protektirana: !!r.protektirana, foto: r.foto || null,
        cijena: broj(r.cijena !== '' ? r.cijena : zaj.cijena), dobavljac: zaj.dobavljac || null,
        datum_primke: zaj.datum_primke || null, primka_id: zaj.primka_id ? Number(zaj.primka_id) : null,
        gb: r.gb && r.pozicija ? r.gb.trim() : null, pozicija: r.gb && r.pozicija ? r.pozicija : null,
      }))
      const s = await api.unesiGume(gume)
      setPoruka(t('Gume.spremljeno', { n: s.length }))
      setRedci([])
    } catch (e) { setGreska(e.message) }
    setRadi(false)
  }

  return (
    <>
      <p className="meta" style={{ marginTop: 0 }}>{t(puni ? 'Gume.unosOpis' : 'Gume.unosOpisKratko')}</p>
      {greska && <div className="greska" onClick={() => setGreska('')}>{greska}</div>}
      {poruka && <div className="meta" style={{ color: '#1f8a5b', marginBottom: 8 }}>✓ {poruka}
        {' '}<button className="btn mali sekund" onClick={gotovo}>{t('Gume.naPopis')}</button></div>}
      <div className="btn-red" style={{ flexWrap: 'wrap' }}>
        <label className="btn">
          📷 {t('Gume.slikaj')}
          <input type="file" accept="image/*" multiple hidden onChange={(e) => { slike(e.target.files); e.target.value = '' }} />
        </label>
        <button className="btn sekund" onClick={() => setRedci((s) => [...s, { ...PRAZNA, protektirana: zaj.protektirana }])}>{t('Gume.rucno')}</button>
      </div>
      {cita > 0 && <div className="pv-meta" style={{ margin: '8px 0' }}><Spinner /> {t('Gume.citam', { n: cita })}</div>}

      <div className="gm-zajednicko">
        <div className="pv-ed-lbl">{t('Gume.zaSve')}</div>
        <div className="gm-polja">
          <label>{t('Gume.primka')}
            <select value={zaj.primka_id} onChange={(e) => setZaj({ ...zaj, primka_id: e.target.value })}>
              <option value="">—</option>
              {primke.map((p) => <option key={p.id} value={p.id}>#{p.id} · {p.dobavljac || '?'}{p.datum ? ' · ' + hrDatum(p.datum) : ''}</option>)}
            </select>
          </label>
          <label>{t('Gume.dobavljac')}<input value={zaj.dobavljac} onChange={(e) => setZaj({ ...zaj, dobavljac: e.target.value })} /></label>
          <label>{t('Gume.datumPrimke')}<input type="date" value={zaj.datum_primke} onChange={(e) => setZaj({ ...zaj, datum_primke: e.target.value })} /></label>
          <label>{t('Gume.cijena')}<input value={zaj.cijena} inputMode="decimal" onChange={(e) => setZaj({ ...zaj, cijena: e.target.value })} /></label>
          <label className="pv-samo"><input type="checkbox" checked={zaj.protektirana}
            onChange={(e) => { setZaj({ ...zaj, protektirana: e.target.checked }); setRedci((s) => s.map((r) => ({ ...r, protektirana: e.target.checked }))) }} />
            {t('Gume.protektirana')}</label>
        </div>
      </div>

      {redci.map((r, i) => {
        const sh = sheme[(r.gb || '').trim()]
        return (
          <div key={i} className={'gm-unos' + (r.nijeProcitano ? ' gm-upozori' : '')}>
            <div className="gm-unos-gl">
              {r.foto && <img src={r.foto} alt="" className="gm-foto" />}
              <b>#{i + 1}</b>
              {r.nijeProcitano && <span className="pv-meta">{t('Gume.provjeri')}</span>}
              <button className="btn mali sekund" style={{ marginLeft: 'auto' }} onClick={() => setRedci((s) => s.filter((_, j) => j !== i))}>✕</button>
            </div>
            <div className="gm-polja">
              <label>{t('Gume.broj')}<input value={r.broj} onChange={(e) => promijeni(i, 'broj', e.target.value)} /></label>
              <label>{t('Gume.dimenzija')}<input value={r.dimenzija} placeholder="385/65 R22.5" onChange={(e) => promijeni(i, 'dimenzija', e.target.value)} /></label>
              <label>{t('Gume.marka')}<input value={r.marka} onChange={(e) => promijeni(i, 'marka', e.target.value)} /></label>
              <label>{t('Gume.model')}<input value={r.model} onChange={(e) => promijeni(i, 'model', e.target.value)} /></label>
              <label>DOT<input value={r.dot} onChange={(e) => promijeni(i, 'dot', e.target.value)} /></label>
              <label>{t('Gume.cijenaOva')}<input value={r.cijena} inputMode="decimal" placeholder={zaj.cijena} onChange={(e) => promijeni(i, 'cijena', e.target.value)} /></label>
              <label className="pv-samo"><input type="checkbox" checked={!!r.protektirana} onChange={(e) => promijeni(i, 'protektirana', e.target.checked)} />{t('Gume.protektirana')}</label>
              {puni && <label>{t('Gume.odmahNaVozilo')}<input value={r.gb} inputMode="numeric" placeholder={t('Gume.gb')} onChange={(e) => vozilo(i, e.target.value)} /></label>}
            </div>
            {sh?.postoji && <ShemaGuma shema={sh} gume={sh.gume} odabrana={r.pozicija} malo
              onKlik={(p) => promijeni(i, 'pozicija', r.pozicija === p ? '' : p)} />}
            {sh && !sh.postoji && <div className="pv-meta">{t('Gume.nemaVozila')}</div>}
            {r.pozicija && <div className="pv-meta">→ GB {r.gb} · {nazivPozicije(t, r.pozicija)}</div>}
          </div>
        )
      })}
      {redci.length > 0 && (
        <div className="btn-red" style={{ marginTop: 10 }}>
          <button className="btn" disabled={radi || redci.some((r) => !String(r.broj).trim())} onClick={spremi}>
            {radi ? t('Gume.spremam') : t('Gume.spremiSve', { n: redci.length })}</button>
        </div>
      )}
    </>
  )
}
