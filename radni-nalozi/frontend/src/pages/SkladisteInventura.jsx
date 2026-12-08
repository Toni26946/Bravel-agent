import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'

// Skladište → Inventura (Toni 04.12.2026.): skladištar ide po policama i broji.
// Upiše šifru, policu i količinu → vidi se u 3D prikazu skladišta. Regale (oznaka,
// broj polica, položaj) upisuje sam u načinu „Regali i police".
const SkladisteGL = lazy(() => import('../skladiste/SkladisteGL'))

const broj = (n) => (n == null || isNaN(Number(n)) ? '' : Number(n).toLocaleString('hr-HR'))
const zaokr = (v) => Math.round(v * 100) / 100
const STRANE = ['E', 'S', 'W', 'N']   // redoslijed za „↻ okreni"
// Uređivanje rasporeda regala (Toni 08.12.2026.): regal se u 3D-u vuče mišem ili prstom; „Poništi" vraća korak unatrag.
const POLJA = ['oznaka', 'opis', 'x', 'z', 'sirina', 'dubina', 'visina', 'police', 'okrenut', 'vrsta']
const isti = (a, b) => POLJA.every((k) => String(a?.[k] ?? '') === String(b?.[k] ?? ''))
const tijelo = (n) => ({
  oznaka: n.oznaka, opis: n.opis || null, okrenut: n.okrenut, vrsta: n.vrsta,
  x: parseFloat(n.x), z: parseFloat(n.z), sirina: parseFloat(n.sirina), dubina: parseFloat(n.dubina),
  visina: parseFloat(n.visina), police: parseInt(n.police, 10),
})
// Koraci nespremljenog nacrta su uvijek na vrhu povijesti; kad se nacrt spremi ili odbaci, miču se.
const bezNacrta = (p) => { let i = p.length; while (i && p[i - 1].v === 'nacrt') i--; return p.slice(0, i) }

export default function SkladisteInventura() {
  const { t } = useT()
  const [podaci, setPodaci] = useState(null)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  // /skladiste/inventura?nacin=regali otvara odmah uređivanje rasporeda (poveznica iz 3D radione)
  const odmahRegali = new URLSearchParams(window.location.search).get('nacin') === 'regali'
  const [nacin, setNacin] = useState(odmahRegali ? 'regali' : 'brojanje')   // brojanje | regali
  const [odabrano, setOdabrano] = useState(null)   // {regal_id, polica, leti}
  const [pogled, setPogled] = useState(odmahRegali ? { vrsta: 'odozgo', t: 0 } : null)
  // brojanje
  const [sifra, setSifra] = useState('')
  const [artikl, setArtikl] = useState(null)       // {naziv,…} | 'trazim' | 'nema' | null
  const [kol, setKol] = useState('')
  const [trazi, setTrazi] = useState('')
  const [sprema, setSprema] = useState(false)
  const sifraRef = useRef(null)
  // premještanje artikla na drugu policu (Toni 08.12.2026.): „⇄" uz artikl → dodir nove police → „Premjesti"
  const [premjesta, setPremjesta] = useState(null)       // stavka koja se seli
  const [zadnjiPomak, setZadnjiPomak] = useState(null)   // za „Poništi premještanje"
  const izLinka = useRef(false)
  // regali
  const [nacrt, setNacrt] = useState(null)         // regal koji se uređuje (lokalno, prije spremanja)
  const [povijest, setPovijest] = useState([])     // za „Poništi": {v:'nacrt'|'spremljeno'|'obrisano', …}
  const nacrtRef = useRef(null)
  nacrtRef.current = nacrt
  const premjestaRef = useRef(null)
  premjestaRef.current = premjesta

  const ucitaj = () => api.inventura().then(setPodaci).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])
  // Raspored je zajednički: tko gleda, sam dobije tuđe izmjene (svake minute i kad se vrati na karticu).
  useEffect(() => {
    const osvjezi = () => {
      if (document.hidden || nacrtRef.current || premjestaRef.current) return
      api.inventura().then((n) => setPodaci((p) => (JSON.stringify(p) === JSON.stringify(n) ? p : n))).catch(() => {})
    }
    const tmr = setInterval(osvjezi, 60000)
    document.addEventListener('visibilitychange', osvjezi)
    return () => { clearInterval(tmr); document.removeEventListener('visibilitychange', osvjezi) }
  }, [])

  // Regali abecednim redom, s brojevima kao brojevima: R1, R2 … R10 (Toni 04.12.2026.).
  const regali = useMemo(() => [...(podaci?.regali || [])].sort((a, b) =>
    String(a.oznaka).localeCompare(String(b.oznaka), 'hr', { numeric: true, sensitivity: 'base' })), [podaci])
  const stavke = podaci?.stavke || []
  const regal = (id) => regali.find((r) => r.id === id)
  const lok = (rid, p) => (regal(rid) ? `${regal(rid).oznaka}-P${p}` : '')

  // Regali za 3D: nacrt (nespremljene izmjene) odmah se vidi u prikazu.
  const regali3d = useMemo(() => {
    if (!nacrt) return regali
    const ostali = regali.filter((r) => r.id !== nacrt.id)
    const st = regal(nacrt.id) || {}
    const br = (k, def) => { const v = parseFloat(nacrt[k]); return v > 0 ? v : (st[k] ?? def) }
    return [...ostali, {
      ...nacrt, id: nacrt.id ?? -1, oznaka: nacrt.oznaka || '?',
      sirina: br('sirina', 1), dubina: br('dubina', 0.5), visina: br('visina', 2.4),
      police: Math.min(20, Math.max(1, parseInt(nacrt.police, 10) || st.police || 1)),
    }]
  }, [regali, nacrt])
  const brojPoMjestu = useMemo(() => {
    const m = {}
    for (const s of stavke) m[`${s.regal_id}:${s.polica}`] = (m[`${s.regal_id}:${s.polica}`] || 0) + 1
    return m
  }, [stavke])

  // Naziv artikla dok se upisuje šifra (Apross šifrarnik).
  useEffect(() => {
    const s = sifra.trim()
    if (!/^\d+$/.test(s)) { setArtikl(null); return }
    setArtikl('trazim')
    const tmr = setTimeout(() => {
      api.arossArtikliTrazi(s)
        .then((l) => setArtikl((l || []).find((a) => String(a.sifra) === s) || 'nema'))
        .catch(() => setArtikl(null))
    }, 300)
    return () => clearTimeout(tmr)
  }, [sifra])

  // Nespremljene izmjene postojećeg regala (novi regal se sprema samo gumbom „Spremi regal").
  const prljav = !!nacrt?.id && !isti(nacrt, regal(nacrt.id))
  const imaIzmjena = !!nacrt && (!nacrt.id || prljav)

  const odaberi = async (o, leti = false) => {
    if (nacin === 'regali') {
      if (nacrt && (nacrt.id ?? -1) === o.regal_id) return   // taj se već uređuje (dodir ne smije poništiti nacrt)
      const r = regal(o.regal_id)
      if (!r) return
      // prelazak na drugi regal sprema izmjene prethodnog
      if (prljav) { if (!(await spremiRegal())) return } else { setPoruka(''); setPovijest(bezNacrta) }
      setNacrt({ ...r }); setOdabrano({ regal_id: r.id, polica: null, leti: false })
      return
    }
    setPoruka('')
    setOdabrano({ regal_id: o.regal_id, polica: o.polica || 1, leti })
    if (!premjesta) setTimeout(() => sifraRef.current?.focus(), 50)   // dok se artikl seli, dodir police bira cilj
  }

  // Poveznice: ?lok=R9-P5 odmah odabere tu policu, ?stavka=<id> odmah započne premještanje tog artikla,
  // ?sifra=<šifra> upiše šifru artikla (ostaje odabrati policu i količinu).
  useEffect(() => {
    if (!podaci || izLinka.current) return
    izLinka.current = true
    const u = new URLSearchParams(window.location.search)
    if (/^\d+$/.test(u.get('sifra') || '')) setSifra(u.get('sifra'))   // iz Stanja skladišta: artikl još nema policu
    const st =(podaci.stavke || []).find((s) => String(s.id) === u.get('stavka'))
    if (st) { setPremjesta(st); setOdabrano({ regal_id: st.regal_id, polica: st.polica, leti: true }); return }
    const m = /^(.+)-P(\d+)$/i.exec(u.get('lok') || '')
    const r = m && (podaci.regali || []).find((x) => String(x.oznaka).toUpperCase() === m[1].toUpperCase())
    if (r && +m[2] >= 1 && +m[2] <= r.police) setOdabrano({ regal_id: r.id, polica: +m[2], leti: true })
  }, [podaci])

  const zapocniPremjestanje = (s) => {
    setGreska(''); setPoruka(''); setZadnjiPomak(null)
    setPremjesta(s); setOdabrano({ regal_id: s.regal_id, polica: s.polica, leti: false })
    setPogled({ vrsta: 'pocetno', t: Date.now() })   // pogled na cijelo skladište, da se vidi kamo
  }
  const ciljDrugi = !!premjesta && !!odabrano?.polica
    && (odabrano.regal_id !== premjesta.regal_id || odabrano.polica !== premjesta.polica)
  const premjesti = async () => {
    if (!ciljDrugi || sprema) return
    setGreska(''); setSprema(true)
    try {
      const o = await api.inventuraPremjesti(premjesta.id, { regal_id: odabrano.regal_id, polica: odabrano.polica })
      setZadnjiPomak({ id: o.stavka.id, prije: o.prije, kol: o.premjesteno, spojeno: o.spojeno, stavka: o.stavka })
      setPremjesta(null)
      await ucitaj()
    } catch (er) { setGreska(er.message) } finally { setSprema(false) }
  }
  const ponistiPomak = async () => {
    const z = zadnjiPomak
    if (!z || sprema) return
    setGreska(''); setSprema(true)
    try {
      // zbrojeno s postojećim → natrag ide samo premještena količina
      await api.inventuraPremjesti(z.id, { regal_id: z.prije.regal_id, polica: z.prije.polica, ...(z.spojeno ? { kolicina: z.kol } : {}) })
      setZadnjiPomak(null)
      setPoruka(t('Inventura.vraceno', { naziv: z.stavka.naziv, lok: z.prije.lokacija }))
      setOdabrano({ regal_id: z.prije.regal_id, polica: z.prije.polica, leti: false })
      await ucitaj()
    } catch (er) { setGreska(er.message) } finally { setSprema(false) }
  }

  const spremi = async (e) => {
    e?.preventDefault()
    if (!odabrano?.polica) { setGreska(t('Inventura.odaberiPolicu')); return }
    const k = parseFloat(String(kol).replace(',', '.'))
    if (!sifra.trim() || isNaN(k)) return
    setGreska(''); setSprema(true)
    try {
      const o = await api.inventuraUpisi({ sifra: parseInt(sifra, 10), regal_id: odabrano.regal_id, polica: odabrano.polica, kolicina: k })
      const s = o.stavka
      setPoruka(t('Inventura.spremljeno', { naziv: s.naziv, kol: broj(s.kolicina), jmj: s.jmj, lok: s.lokacija })
        + (o.bilo != null && o.bilo !== s.kolicina ? t('Inventura.bilo', { n: broj(o.bilo) }) : ''))
      setSifra(''); setKol(''); setArtikl(null); setZadnjiPomak(null)
      await ucitaj()
      sifraRef.current?.focus()
    } catch (er) { setGreska(er.message) } finally { setSprema(false) }
  }

  const obrisiStavku = async (s) => {
    if (!window.confirm(t('Inventura.obrisiPitanje', { naziv: s.naziv, lok: s.lokacija }))) return
    try {
      await api.inventuraObrisi(s.id)
      setZadnjiPomak(null); if (premjesta?.id === s.id) setPremjesta(null)
      ucitaj()
    } catch (er) { setGreska(er.message) }
  }

  // --- regali ---
  // Svaka izmjena nacrta je jedan korak za „Poništi" (tipkanje u isto polje = jedan korak).
  const mijenjaj = (fn, kljuc) => {
    if (!nacrt) return
    const novo = fn(nacrt)
    if (isti(novo, nacrt)) return
    setPovijest((p) => {
      const z = p[p.length - 1]
      if (kljuc && z?.v === 'nacrt' && z.kljuc === kljuc) return p
      return [...p.slice(-49), { v: 'nacrt', prije: nacrt, kljuc }]
    })
    setNacrt(novo)
  }
  const pomakni = (dx, dz) => mijenjaj((n) => ({
    ...n,
    x: zaokr(Math.min(podaci.soba.w, Math.max(0, n.x + dx))),
    z: zaokr(Math.min(podaci.soba.d, Math.max(0, n.z + dz))),
  }))
  // kraj povlačenja u 3D-u (miš ili prst)
  const povuceno = (id, x, z) => { if (nacrt && (nacrt.id ?? -1) === id) mijenjaj((n) => ({ ...n, x: zaokr(x), z: zaokr(z) })) }
  const okreni = () => mijenjaj((n) => ({ ...n, okrenut: STRANE[(STRANE.indexOf(n.okrenut) + 1) % 4] }))
  const polje = (k, v) => mijenjaj((n) => ({ ...n, [k]: v }), k)
  const brojPolje = (k) => (e) => polje(k, e.target.value)
  const noviRegal = () => {
    const zadnji = regali.reduce((a, r) => Math.max(a, parseInt(String(r.oznaka).replace(/\D/g, ''), 10) || 0), 0)
    setPovijest(bezNacrta); setPoruka('')
    setNacrt({ id: null, oznaka: `R${zadnji + 1}`, opis: '', x: zaokr(podaci.soba.w / 2), z: 9, sirina: 1, dubina: 0.5, visina: 2.4, police: 5, okrenut: 'E', vrsta: 'drvo' })
    setOdabrano({ regal_id: -1, polica: null, leti: false })
  }
  const spremiRegal = async () => {
    setGreska('')
    const prije = nacrt.id ? regal(nacrt.id) : null
    try {
      const r = nacrt.id ? await api.regalUredi(nacrt.id, tijelo(nacrt)) : await api.regalNovi(tijelo(nacrt))
      setPovijest((p) => [...bezNacrta(p).slice(-49), { v: 'spremljeno', id: r.id, prije }])
      setPoruka(t('Inventura.regalSpremljen', { oz: r.oznaka }))
      setNacrt(null); setOdabrano({ regal_id: r.id, polica: null })
      await ucitaj()
      return r
    } catch (er) { setGreska(er.message); return null }
  }
  const obrisiRegal = async () => {
    if (!nacrt?.id || !window.confirm(t('Inventura.obrisiRegalPitanje', { oz: nacrt.oznaka }))) return
    const prije = regal(nacrt.id)
    try {
      await api.regalObrisi(nacrt.id)
      setPovijest((p) => [...bezNacrta(p).slice(-49), { v: 'obrisano', prije }])
      setPoruka(t('Inventura.regalObrisan', { oz: prije.oznaka }))
      setNacrt(null); setOdabrano(null); ucitaj()
    } catch (er) { setGreska(er.message) }
  }
  const odustani = () => { setPovijest(bezNacrta); setNacrt(null); setOdabrano(null) }
  // „Poništi": prvo koraci nespremljenog nacrta, zatim zadnje spremljene izmjene (vraća se i na poslužitelju → vrijedi za sve).
  const mozePonistiti = povijest.length > 0 || (!!nacrt && !nacrt.id)
  const ponisti = async () => {
    setGreska('')
    const z = povijest[povijest.length - 1]
    if (z?.v === 'nacrt') {
      setPovijest((p) => p.slice(0, -1)); setNacrt(z.prije); setOdabrano({ regal_id: z.prije.id ?? -1, polica: null })
      return
    }
    if (nacrt && !nacrt.id) { odustani(); return }   // novi regal bez ijedne izmjene → samo ga makni
    if (!z) return
    try {
      let oz = z.prije?.oznaka, sel = null
      if (z.v === 'spremljeno' && z.prije) {
        await api.regalUredi(z.id, tijelo(z.prije)); sel = z.id
        setPoruka(t('Inventura.ponisteno', { oz }))
      } else if (z.v === 'spremljeno') {
        oz = regal(z.id)?.oznaka || ''
        await api.regalObrisi(z.id)
        setPoruka(t('Inventura.ponistenoNovi', { oz }))
      } else {
        const r = await api.regalNovi(tijelo(z.prije)); sel = r.id
        setPovijest((p) => p.map((e) => (e.id === z.prije.id ? { ...e, id: r.id } : e)))   // vraćeni regal ima novi id
        setPoruka(t('Inventura.ponistenoObrisan', { oz }))
      }
      setPovijest((p) => p.slice(0, -1))
      setNacrt(null); setOdabrano(sel ? { regal_id: sel, polica: null } : null)
      await ucitaj()
    } catch (er) { setGreska(er.message) }
  }
  const promijeniNacin = async (n) => {
    if (n === nacin) return
    if (prljav) { if (!(await spremiRegal())) return } else setPoruka('')
    setPovijest(bezNacrta)
    setNacin(n); setNacrt(null); setOdabrano(null); setGreska(''); setPremjesta(null); setZadnjiPomak(null)
    if (n === 'regali') setPogled({ vrsta: 'odozgo', t: Date.now() })   // tlocrt: tako se regali najlakše vuku
  }

  if (!podaci) return <Layout naslov={t('Inventura.naslov')}>{greska ? <div className="greska">{greska}</div> : <Spinner />}</Layout>

  const odabraniRegal = odabrano ? regal(odabrano.regal_id) : null
  const naPolici = odabrano?.polica ? stavke.filter((s) => s.regal_id === odabrano.regal_id && s.polica === odabrano.polica) : []
  const q = trazi.trim().toLowerCase()
  const filtrirane = q ? stavke.filter((s) => `${s.naziv} ${s.sifra} ${s.lokacija} ${s.kataloski || ''}`.toLowerCase().includes(q)) : stavke

  return (
    <Layout naslov={t('Inventura.naslov')} siroko>
      <div className="btn-red" style={{ marginBottom: 8 }}>
        <button className={'btn mali' + (nacin === 'brojanje' ? '' : ' sekund')} onClick={() => promijeniNacin('brojanje')}>{t('Inventura.brojanje')}</button>
        <button className={'btn mali' + (nacin === 'regali' ? '' : ' sekund')} onClick={() => promijeniNacin('regali')}>{t('Inventura.regali')}</button>
      </div>
      <p className="meta" style={{ marginTop: 0 }}>{nacin === 'brojanje' ? t('Inventura.uputaBrojanje') : t('Inventura.uputaRegali')}</p>

      <div className={'skl3d' + (nacin === 'regali' ? ' uredi' : '')}>
        <Suspense fallback={<Spinner />}>
          <SkladisteGL soba={podaci.soba} regali={regali3d} brojPoMjestu={brojPoMjestu} odabrano={odabrano}
            nacin={nacin} onOdaberi={(o) => odaberi(o, false)} pogled={pogled}
            uredi={nacin === 'regali' && nacrt ? (nacrt.id ?? -1) : null} onPomakni={povuceno}
            izvor={premjesta ? { regal_id: premjesta.regal_id, polica: premjesta.polica } : null} />
        </Suspense>
        <div className="skl3d-gumbi">
          <button className="btn sekund mali" onClick={() => setPogled({ vrsta: 'odozgo', t: Date.now() })}>{t('Inventura.odozgo')}</button>
          <button className="btn sekund mali" onClick={() => setPogled({ vrsta: 'pocetno', t: Date.now() })}>{t('Inventura.pocetno')}</button>
        </div>
        {nacin === 'regali' && (
          <div className="skl3d-alat">
            {nacrt && <span className="skl3d-koji">{nacrt.oznaka || '?'}{imaIzmjena ? ` · ${t('Inventura.nespremljeno')}` : ` · ${t('Inventura.povuci')}`}</span>}
            {nacrt && <button className="btn sekund mali" onClick={okreni}>{t('Inventura.okreni')}</button>}
            <button className="btn sekund mali" disabled={!mozePonistiti} onClick={ponisti}>{t('Inventura.ponisti')}</button>
            {nacrt && <button className="btn mali" disabled={!imaIzmjena} onClick={spremiRegal}>{t('Inventura.spremi')}</button>}
          </div>
        )}
        {nacin === 'brojanje' && premjesta && (
          <div className="skl3d-alat">
            <span className="skl3d-koji">{premjesta.sifra} · {premjesta.lokacija} → {ciljDrugi ? lok(odabrano.regal_id, odabrano.polica) : t('Inventura.dodirniNovu')}</span>
            <button className="btn mali" disabled={!ciljDrugi || sprema} onClick={premjesti}>{t('Inventura.premjesti')}</button>
            <button className="btn sekund mali" onClick={() => setPremjesta(null)}>{t('Inventura.odustani')}</button>
          </div>
        )}
      </div>

      {greska && <div className="greska">{greska}</div>}
      {poruka && <div className="uspjeh" style={{ margin: '8px 0' }}>{poruka}</div>}
      {nacin === 'brojanje' && zadnjiPomak && !premjesta && (
        <div className="uspjeh inv-pomak" style={{ margin: '8px 0' }}>
          <span>
            {t('Inventura.premjesteno', { naziv: zadnjiPomak.stavka.naziv, od: zadnjiPomak.prije.lokacija, na: zadnjiPomak.stavka.lokacija })}
            {zadnjiPomak.spojeno ? t('Inventura.premjestenoZbroj', { kol: broj(zadnjiPomak.stavka.kolicina), jmj: zadnjiPomak.stavka.jmj }) : ''}
          </span>
          <button className="btn sekund mali" disabled={sprema} onClick={ponistiPomak}>{t('Inventura.ponisti')}</button>
        </div>
      )}

      {nacin === 'brojanje' ? (
        <>
          <div className="karta" style={{ marginTop: 8 }}>
            {premjesta && (
              <p style={{ margin: '0 0 8px' }}>
                {t('Inventura.premjestas', { naziv: premjesta.naziv, sifra: premjesta.sifra, kol: broj(premjesta.kolicina), jmj: premjesta.jmj, lok: premjesta.lokacija })}
              </p>
            )}
            <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
              <div style={{ flex: '1 1 140px' }}>
                <label style={{ marginTop: 0 }}>{t('Inventura.regal')}</label>
                <select style={{ width: '100%' }} value={odabrano?.regal_id || ''}
                  onChange={(e) => e.target.value && odaberi({ regal_id: parseInt(e.target.value, 10), polica: 1 }, true)}>
                  <option value="">—</option>
                  {regali.map((r) => <option key={r.id} value={r.id}>{r.oznaka}{r.opis ? ` · ${r.opis}` : ''}</option>)}
                </select>
              </div>
              {odabraniRegal && (
                <div style={{ flex: '2 1 220px' }}>
                  <label style={{ marginTop: 0 }}>{t('Inventura.polica')} <span className="meta">({t('Inventura.najniza')})</span></label>
                  <div className="inv-police">
                    {Array.from({ length: odabraniRegal.police }, (_, i) => i + 1).map((p) => (
                      <button key={p} type="button" className={'btn mali' + (odabrano.polica === p ? '' : ' sekund')}
                        onClick={() => odaberi({ regal_id: odabraniRegal.id, polica: p }, true)}>
                        P{p}{brojPoMjestu[`${odabraniRegal.id}:${p}`] ? ` · ${brojPoMjestu[`${odabraniRegal.id}:${p}`]}` : ''}
                      </button>
                    ))}
                  </div>
                </div>
              )}
            </div>

            {premjesta ? (
              <div className="btn-red" style={{ marginTop: 10 }}>
                <button className="btn" disabled={!ciljDrugi || sprema} onClick={premjesti}>
                  {t('Inventura.premjesti')}{ciljDrugi ? ` → ${lok(odabrano.regal_id, odabrano.polica)}` : ''}
                </button>
                <button className="btn sekund" onClick={() => setPremjesta(null)}>{t('Inventura.odustani')}</button>
              </div>
            ) : (<>
            <form onSubmit={spremi} style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'flex-end', marginTop: 8 }}>
              <div style={{ flex: '1 1 140px' }}>
                <label style={{ marginTop: 0 }}>{t('Inventura.sifra')}</label>
                <input ref={sifraRef} style={{ width: '100%' }} inputMode="numeric" value={sifra}
                  onChange={(e) => setSifra(e.target.value.replace(/\D/g, ''))} placeholder="27611" />
              </div>
              <div style={{ flex: '1 1 110px' }}>
                <label style={{ marginTop: 0 }}>{t('Inventura.kolicina')}</label>
                <input style={{ width: '100%' }} inputMode="decimal" value={kol}
                  onChange={(e) => setKol(e.target.value.replace(/[^0-9.,]/g, ''))} placeholder="0" />
              </div>
              <button className="btn" type="submit" disabled={sprema || !odabrano?.polica || !sifra || kol === '' || artikl === 'nema'}
                style={{ flex: '0 0 auto' }}>
                {t('Inventura.spremi')}{odabrano?.polica ? ` → ${lok(odabrano.regal_id, odabrano.polica)}` : ''}
              </button>
            </form>
            <div className="meta" style={{ minHeight: 20, marginTop: 4 }}>
              {artikl === 'trazim' ? t('Inventura.trazim')
                : artikl === 'nema' ? <span style={{ color: 'var(--crvena, #c0392b)' }}>{t('Inventura.nemaSifre')}</span>
                : artikl ? <strong>{artikl.naziv}{artikl.kataloskiBroj ? ` (${artikl.kataloskiBroj})` : ''}</strong> : ''}
            </div>
            </>)}
          </div>

          {odabrano?.polica && (
            <div className="karta" style={{ marginTop: 8 }}>
              <h3 style={{ marginTop: 0 }}>{t('Inventura.naPolici', { lok: lok(odabrano.regal_id, odabrano.polica) })}</h3>
              {naPolici.length === 0 ? <p className="meta">{t('Inventura.praznaPolica')}</p> : naPolici.map((s) => (
                <RedStavke key={s.id} s={s} t={t} onObrisi={obrisiStavku} onPremjesti={zapocniPremjestanje} seli={premjesta?.id === s.id} />
              ))}
            </div>
          )}

          <div className="karta" style={{ marginTop: 8 }}>
            <h3 style={{ marginTop: 0 }}>{t('Inventura.svePrebrojano', { n: stavke.length })}</h3>
            <input style={{ width: '100%', marginBottom: 6 }} value={trazi} onChange={(e) => setTrazi(e.target.value)} placeholder={t('Inventura.trazi')} />
            {filtrirane.slice(0, 300).map((s) => (
              <RedStavke key={s.id} s={s} t={t} onObrisi={obrisiStavku} onPremjesti={zapocniPremjestanje} seli={premjesta?.id === s.id}
                onKlik={() => odaberi({ regal_id: s.regal_id, polica: s.polica }, true)} />
            ))}
          </div>
        </>
      ) : (
        <div className="karta" style={{ marginTop: 8 }}>
          {!nacrt ? (
            <>
              <p className="meta" style={{ marginTop: 0 }}>{t('Inventura.odaberiRegal')}</p>
              <div className="inv-police">
                {regali.map((r) => (
                  <button key={r.id} className="btn sekund mali" onClick={() => odaberi({ regal_id: r.id }, true)}>{r.oznaka}</button>
                ))}
              </div>
              <div className="btn-red" style={{ marginTop: 10 }}>
                <button className="btn mali" onClick={noviRegal}>{t('Inventura.noviRegal')}</button>
                {povijest.length > 0 && <button className="btn sekund mali" onClick={ponisti}>{t('Inventura.ponisti')}</button>}
              </div>
            </>
          ) : (
            <>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
                <div style={{ flex: '1 1 140px' }}>
                  <label style={{ marginTop: 0 }}>{t('Inventura.oznaka')}</label>
                  <input style={{ width: '100%' }} value={nacrt.oznaka} maxLength={20} onChange={(e) => polje('oznaka', e.target.value.toUpperCase())} />
                </div>
                <div style={{ flex: '2 1 200px' }}>
                  <label style={{ marginTop: 0 }}>{t('Inventura.opis')}</label>
                  <input style={{ width: '100%' }} value={nacrt.opis || ''} maxLength={200} onChange={(e) => polje('opis', e.target.value)} />
                </div>
                <div style={{ flex: '1 1 100px' }}>
                  <label style={{ marginTop: 0 }}>{t('Inventura.brojPolica')}</label>
                  <input style={{ width: '100%' }} type="number" min="1" max="20" value={nacrt.police} onChange={brojPolje('police')} />
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 6 }}>
                <div style={{ flex: '2 1 200px' }}>
                  <label style={{ marginTop: 0 }}>{t('Inventura.strana')}</label>
                  <select style={{ width: '100%' }} value={nacrt.okrenut} onChange={(e) => polje('okrenut', e.target.value)}>
                    {['E', 'W', 'N', 'S'].map((s) => <option key={s} value={s}>{t('Inventura.strana' + s)}</option>)}
                  </select>
                </div>
                <div style={{ flex: '1 1 120px' }}>
                  <label style={{ marginTop: 0 }}>{t('Inventura.vrsta')}</label>
                  <select style={{ width: '100%' }} value={nacrt.vrsta} onChange={(e) => polje('vrsta', e.target.value)}>
                    <option value="drvo">{t('Inventura.drvo')}</option>
                    <option value="metal">{t('Inventura.metal')}</option>
                  </select>
                </div>
              </div>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 6 }}>
                {[['sirina', 'Inventura.sirina'], ['dubina', 'Inventura.dubina'], ['visina', 'Inventura.visina']].map(([k, l]) => (
                  <div key={k} style={{ flex: '1 1 90px' }}>
                    <label style={{ marginTop: 0 }}>{t(l)}</label>
                    <input style={{ width: '100%' }} type="number" step="0.05" min="0.1" value={nacrt[k]} onChange={brojPolje(k)} />
                  </div>
                ))}
              </div>
              <label>{t('Inventura.polozaj')} <span className="meta">(x {broj(nacrt.x)} m · z {broj(nacrt.z)} m)</span></label>
              <div className="inv-strelice">
                <button className="btn sekund mali" onClick={() => pomakni(0, -0.1)}>{t('Inventura.sjever')}</button>
                <button className="btn sekund mali" onClick={() => pomakni(-0.1, 0)}>{t('Inventura.zapad')}</button>
                <button className="btn sekund mali" onClick={okreni}>{t('Inventura.okreni')}</button>
                <button className="btn sekund mali" onClick={() => pomakni(0.1, 0)}>{t('Inventura.istok')}</button>
                <button className="btn sekund mali" onClick={() => pomakni(0, 0.1)}>{t('Inventura.jug')}</button>
              </div>
              {nacrt.izmijenio && <p className="meta">{t('Inventura.izmijenio', { ime: nacrt.izmijenio })}</p>}
              <div className="btn-red" style={{ marginTop: 10 }}>
                <button className="btn" onClick={spremiRegal}>{t('Inventura.spremiRegal')}</button>
                <button className="btn sekund" disabled={!mozePonistiti} onClick={ponisti}>{t('Inventura.ponisti')}</button>
                <button className="btn sekund" onClick={odustani}>{t('Inventura.odustani')}</button>
                {nacrt.id && <button className="btn sekund" style={{ marginLeft: 'auto' }} onClick={obrisiRegal}>🗑 {t('Inventura.obrisiRegal')}</button>}
              </div>
            </>
          )}
        </div>
      )}
    </Layout>
  )
}

function RedStavke({ s, t, onObrisi, onKlik, onPremjesti, seli }) {
  return (
    <div className={'inv-red' + (seli ? ' seli' : '')} onClick={onKlik} style={onKlik ? { cursor: 'pointer' } : undefined}>
      <div style={{ minWidth: 0, flex: 1 }}>
        <div><span className="sdr-sifra">{s.sifra}</span> {s.naziv}</div>
        <div className="meta">{s.kataloski ? `${s.kataloski} · ` : ''}{s.upisao || ''}</div>
      </div>
      <span className="inv-lok">{s.lokacija}</span>
      <strong style={{ whiteSpace: 'nowrap' }}>{broj(s.kolicina)} {s.jmj}</strong>
      <button className="btn sekund mali" title={t('Inventura.premjestiNaslov')} aria-label={t('Inventura.premjestiNaslov')}
        onClick={(e) => { e.stopPropagation(); onPremjesti(s) }}>⇄</button>
      <button className="btn sekund mali" title={t('Inventura.obrisi')} onClick={(e) => { e.stopPropagation(); onObrisi(s) }}>✕</button>
    </div>
  )
}
