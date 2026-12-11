import { useEffect, useMemo, useRef, useState } from 'react'
import { api, medijUrl } from './api'
import { Spinner, Prazno } from './ui'
import { useT } from './i18n'

// ALAT RADIONE — svakodnevni alat radione s nazivom i slikom te evidencijom popravaka:
// „Na popravak" (što je alatu, tko popravlja, datum) → „Popravljeno" (što je napravljeno,
// datum povrata). „Popravci" pokazuje sve dosadašnje popravke tog alata
// (WhatsApp prijava Veljka #720, 11.12.2026.).

const danas = () => {
  const x = new Date()
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`
}
// „2026-12-11" → „11.12.2026."
const hrDatum = (s) => {
  const m = String(s || '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  return m ? `${m[3]}.${m[2]}.${m[1]}.` : '—'
}
const bezKvacica = (s) => String(s || '').toLowerCase().replace(/đ/g, 'd').normalize('NFD').replace(/[̀-ͯ]/g, '')

export default function AlatRadione() {
  const { t } = useT()
  const [alati, setAlati] = useState(null)
  const [svi, setSvi] = useState(false)          // i alat maknut s popisa
  const [filter, setFilter] = useState('sve')    // sve | ispravan | popravak
  const [trazi, setTrazi] = useState('')
  const [novo, setNovo] = useState(null)         // obrazac za novi alat
  const [uredi, setUredi] = useState(null)       // { id, naziv, napomena }
  const [popravak, setPopravak] = useState(null) // { id, opis, serviser, datum } — slanje na popravak
  const [povrat, setPovrat] = useState(null)     // { id, sto, datum } — popravljeno
  const [popravci, setPopravci] = useState({})   // alat_id → popis popravaka
  const [radi, setRadi] = useState(null)         // id alata na kojem traje spremanje
  const [poruka, setPoruka] = useState('')
  const [greska, setGreska] = useState('')
  const [povecana, setPovecana] = useState(null)
  const kameraRef = useRef(null)
  const zamjenaRef = useRef(null)
  const zamjenaId = useRef(null)

  const ucitaj = (s = svi) => api.alatRadione(s)
    .then((x) => { setAlati(x); setGreska('') })
    .catch((e) => setGreska(e.message || t('AlatRadione.greska')))
  useEffect(() => { ucitaj(svi) }, [svi])

  const zamijeni = (a) => setAlati((lst) => (lst || []).map((x) => (x.id === a.id ? a : x)))
  const osvjeziPopravke = (id) => {
    if (!popravci[id]) return
    api.popravciAlataRadione(id).then((p) => setPopravci((s) => ({ ...s, [id]: p }))).catch(() => {})
  }
  const greskaPoruka = (e) => setPoruka('⚠ ' + (e.message || t('AlatRadione.greska')))

  const vidljivi = useMemo(() => {
    const q = bezKvacica(trazi).trim()
    return (alati || []).filter((a) => {
      if (filter === 'ispravan' && a.na_popravku) return false
      if (filter === 'popravak' && !a.na_popravku) return false
      return !q || bezKvacica(`${a.naziv} ${a.napomena || ''} ${a.na_popravku?.serviser || ''}`).includes(q)
    })
  }, [alati, filter, trazi])
  const naPopravku = (alati || []).filter((a) => a.na_popravku).length

  const spremiNovi = async () => {
    if (!novo.naziv.trim()) { setPoruka('⚠ ' + t('AlatRadione.upisiNaziv')); return }
    setRadi('novo'); setPoruka('')
    const fd = new FormData()
    fd.append('naziv', novo.naziv.trim())
    if (novo.napomena.trim()) fd.append('napomena', novo.napomena.trim())
    if (novo.slika) fd.append('slika', novo.slika)
    try {
      await api.dodajAlatRadione(fd)
      setNovo(null)
      setPoruka(t('AlatRadione.dodano'))
      await ucitaj()
    } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const spremiUredeno = async () => {
    if (!uredi.naziv.trim()) { setPoruka('⚠ ' + t('AlatRadione.upisiNaziv')); return }
    setRadi(uredi.id); setPoruka('')
    const fd = new FormData()
    fd.append('naziv', uredi.naziv.trim())
    fd.append('napomena', uredi.napomena.trim())
    try { zamijeni(await api.urediAlatRadione(uredi.id, fd)); setUredi(null) } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const posaljiNaPopravak = async (a) => {
    if (!popravak.opis.trim()) { setPoruka('⚠ ' + t('AlatRadione.upisiKvar')); return }
    setRadi(a.id); setPoruka('')
    const fd = new FormData()
    fd.append('opis', popravak.opis.trim())
    if (popravak.serviser.trim()) fd.append('serviser', popravak.serviser.trim())
    if (popravak.datum) fd.append('datum', popravak.datum)
    try {
      zamijeni(await api.alatRadioneNaPopravak(a.id, fd))
      setPopravak(null)
      setPoruka(t('AlatRadione.poslanoPoruka', { naziv: a.naziv }))
      osvjeziPopravke(a.id)
    } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const spremiPovrat = async (a) => {
    setRadi(a.id); setPoruka('')
    const fd = new FormData()
    if (povrat.sto.trim()) fd.append('sto_napravljeno', povrat.sto.trim())
    if (povrat.datum) fd.append('datum', povrat.datum)
    try {
      zamijeni(await api.alatRadionePopravljeno(a.id, fd))
      setPovrat(null)
      setPoruka(t('AlatRadione.popravljenoPoruka', { naziv: a.naziv }))
      osvjeziPopravke(a.id)
    } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const prikaziPopravke = async (a) => {
    if (popravci[a.id]) { setPopravci((s) => { const n = { ...s }; delete n[a.id]; return n }); return }
    try {
      const p = await api.popravciAlataRadione(a.id)
      setPopravci((s) => ({ ...s, [a.id]: p }))
    } catch (e) { greskaPoruka(e) }
  }

  const makni = async (a) => {
    if (!window.confirm(t('AlatRadione.potvrdiMakni', { naziv: a.naziv }))) return
    try {
      const n = await api.makniAlatRadione(a.id)
      if (svi) zamijeni(n); else setAlati((lst) => (lst || []).filter((x) => x.id !== a.id))
      setUredi(null)
    } catch (e) { greskaPoruka(e) }
  }

  const naPopis = async (a) => {
    try { zamijeni(await api.vratiNaPopisAlatRadione(a.id)) } catch (e) { greskaPoruka(e) }
  }

  const zamijeniSliku = async (e) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f || !zamjenaId.current) return
    const fd = new FormData()
    fd.append('slika', f)
    try {
      zamijeni(await api.slikaAlataRadione(zamjenaId.current, fd))
      setPoruka(t('AlatRadione.slikaSpremljena'))
    } catch (er) { greskaPoruka(er) }
  }

  return (
    <div>
      <input ref={zamjenaRef} type="file" accept="image/*" capture="environment" onChange={zamijeniSliku} style={{ display: 'none' }} />
      <p className="meta" style={{ marginTop: 0 }}>{t('AlatRadione.opis')}</p>

      {novo ? (
        <div className="karta" style={{ marginBottom: 12 }}>
          <h3>{t('AlatRadione.noviAlat')}</h3>
          <label style={{ marginTop: 6 }}>{t('AlatRadione.naziv')}</label>
          <input className="pretraga-input" value={novo.naziv} autoFocus
            onChange={(e) => setNovo({ ...novo, naziv: e.target.value })} placeholder={t('AlatRadione.primjerNaziva')} />
          <label style={{ marginTop: 8 }}>{t('AlatRadione.napomena')}</label>
          <input className="pretraga-input" value={novo.napomena}
            onChange={(e) => setNovo({ ...novo, napomena: e.target.value })} placeholder={t('AlatRadione.primjerNapomene')} />
          <input ref={kameraRef} type="file" accept="image/*" capture="environment" style={{ display: 'none' }}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) setNovo((n) => ({ ...n, slika: f })) }} />
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 10, flexWrap: 'wrap' }}>
            <button type="button" className="btn mali sekund" onClick={() => kameraRef.current?.click()}>
              {novo.slika ? t('AlatRadione.slikajPonovno') : t('AlatRadione.slikaj')}
            </button>
            {novo.slika && (
              <img src={URL.createObjectURL(novo.slika)} alt="" style={{ width: 64, height: 64, objectFit: 'cover', borderRadius: 8 }} />
            )}
          </div>
          <div className="btn-red" style={{ marginTop: 10 }}>
            <button className="btn mali" disabled={radi === 'novo'} onClick={spremiNovi}>{radi === 'novo' ? t('AlatRadione.spremam') : t('AlatRadione.spremi')}</button>
            <button className="btn mali sekund" onClick={() => setNovo(null)}>{t('AlatRadione.odustani')}</button>
          </div>
        </div>
      ) : (
        <button className="btn mali" style={{ marginBottom: 10 }}
          onClick={() => { setNovo({ naziv: '', napomena: '', slika: null }); setPoruka('') }}>{t('AlatRadione.dodaj')}</button>
      )}

      {poruka && <div className={poruka.startsWith('⚠') ? 'greska' : 'meta'} style={{ marginBottom: 8, color: poruka.startsWith('⚠') ? undefined : '#1f8a5b' }}>{poruka}</div>}

      <input className="pretraga-input" style={{ marginBottom: 8 }} placeholder={t('AlatRadione.trazi')}
        value={trazi} onChange={(e) => setTrazi(e.target.value)} />
      <div className="vz-filteri">
        <button className={'vz-fil' + (filter === 'sve' ? ' akt' : '')} onClick={() => setFilter('sve')}>{t('AlatRadione.fSve')}</button>
        <button className={'vz-fil' + (filter === 'ispravan' ? ' akt' : '')} onClick={() => setFilter('ispravan')}>{t('AlatRadione.fIspravan')}</button>
        <button className={'vz-fil' + (filter === 'popravak' ? ' akt' : '')} onClick={() => setFilter('popravak')}>{t('AlatRadione.fNaPopravku', { n: naPopravku })}</button>
        <button className={'vz-fil' + (svi ? ' akt' : '')} onClick={() => setSvi(!svi)}>{t('AlatRadione.fMaknuti')}</button>
      </div>

      {greska ? <div className="greska">{greska}</div>
        : alati === null ? <Spinner />
        : vidljivi.length === 0 ? <Prazno emo="🧰" tekst={(alati || []).length ? t('AlatRadione.nistaNadjeno') : t('AlatRadione.prazno')} />
        : vidljivi.map((a) => (
          <div key={a.id} className="karta" style={{ opacity: a.aktivan ? 1 : 0.6 }}>
            <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
              {a.slika ? (
                <img src={medijUrl(a.slika)} alt={a.naziv} onClick={() => setPovecana(a.slika)}
                  style={{ width: 80, height: 80, objectFit: 'cover', borderRadius: 8, cursor: 'zoom-in', flexShrink: 0 }} />
              ) : (
                <button type="button" className="btn mali sekund" title={t('AlatRadione.dodajSliku')}
                  onClick={() => { zamjenaId.current = a.id; zamjenaRef.current?.click() }}
                  style={{ width: 80, height: 80, flexShrink: 0, fontSize: 26, padding: 0 }}>📷</button>
              )}
              <div style={{ flex: 1, minWidth: 0 }}>
                {uredi?.id === a.id ? (
                  <div>
                    <input className="pretraga-input" value={uredi.naziv} autoFocus
                      onChange={(e) => setUredi({ ...uredi, naziv: e.target.value })} />
                    <input className="pretraga-input" style={{ marginTop: 6 }} value={uredi.napomena} placeholder={t('AlatRadione.napomena')}
                      onChange={(e) => setUredi({ ...uredi, napomena: e.target.value })} />
                    <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
                      <button className="btn mali" disabled={radi === a.id} onClick={spremiUredeno}>{t('AlatRadione.spremi')}</button>
                      <button className="btn mali sekund" onClick={() => setUredi(null)}>{t('AlatRadione.odustani')}</button>
                      {a.slika && <button className="btn mali sekund" onClick={() => { zamjenaId.current = a.id; zamjenaRef.current?.click() }}>{t('AlatRadione.novaSlika')}</button>}
                      {a.aktivan && <button className="btn mali sekund" onClick={() => makni(a)}>{t('AlatRadione.makni')}</button>}
                    </div>
                  </div>
                ) : (
                  <>
                    <h3 style={{ margin: 0, overflowWrap: 'anywhere' }}>{a.naziv}</h3>
                    {a.napomena && <div className="meta" style={{ overflowWrap: 'anywhere' }}>{a.napomena}</div>}
                  </>
                )}
                {!a.aktivan ? (
                  <div className="meta" style={{ marginTop: 4 }}>{t('AlatRadione.maknut')}</div>
                ) : a.na_popravku ? (
                  <div style={{ marginTop: 4, color: '#b45309', fontWeight: 600 }}>
                    🔧 {t('AlatRadione.naPopravku', { datum: hrDatum(a.na_popravku.poslano) })}
                    <div className="meta" style={{ fontWeight: 400, overflowWrap: 'anywhere' }}>
                      {a.na_popravku.opis}
                      {a.na_popravku.serviser ? ` · ${t('AlatRadione.kodServisera', { serviser: a.na_popravku.serviser })}` : ''}
                    </div>
                  </div>
                ) : (
                  <div style={{ marginTop: 4, color: '#1f8a5b', fontWeight: 600 }}>
                    🟢 {t('AlatRadione.ispravan')}
                    {a.zadnji_popravak?.vraceno && (
                      <span className="meta" style={{ fontWeight: 400 }}> · {t('AlatRadione.zadnjiPopravak', { datum: hrDatum(a.zadnji_popravak.vraceno) })}</span>
                    )}
                  </div>
                )}
              </div>
            </div>

            {/* Obrazac „Na popravak" — ispod svog alata (ne na vrhu stranice) */}
            {popravak?.id === a.id && (
              <div style={{ marginTop: 8, borderTop: '1px solid var(--rub)', paddingTop: 8 }}>
                <strong>{t('AlatRadione.popravakNaslov')}</strong>
                <label style={{ marginTop: 6 }}>{t('AlatRadione.stoJeBilo')}</label>
                <input className="pretraga-input" value={popravak.opis} autoFocus placeholder={t('AlatRadione.primjerKvara')}
                  onChange={(e) => setPopravak({ ...popravak, opis: e.target.value })} />
                <div style={{ display: 'flex', gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
                  <div style={{ flex: '2 1 180px', minWidth: 0 }}>
                    <label>{t('AlatRadione.serviser')}</label>
                    <input className="pretraga-input" value={popravak.serviser} placeholder={t('AlatRadione.primjerServisera')}
                      onChange={(e) => setPopravak({ ...popravak, serviser: e.target.value })} />
                  </div>
                  <div style={{ flex: '1 1 140px', minWidth: 0 }}>
                    <label>{t('AlatRadione.datumSlanja')}</label>
                    <input className="pretraga-input" type="date" max={danas()} value={popravak.datum}
                      onChange={(e) => setPopravak({ ...popravak, datum: e.target.value })} />
                  </div>
                </div>
                <div className="btn-red" style={{ marginTop: 8 }}>
                  <button className="btn mali" disabled={radi === a.id} onClick={() => posaljiNaPopravak(a)}>{radi === a.id ? t('AlatRadione.spremam') : t('AlatRadione.spremi')}</button>
                  <button className="btn mali sekund" onClick={() => setPopravak(null)}>{t('AlatRadione.odustani')}</button>
                </div>
              </div>
            )}

            {/* Obrazac „Popravljeno" */}
            {povrat?.id === a.id && (
              <div style={{ marginTop: 8, borderTop: '1px solid var(--rub)', paddingTop: 8 }}>
                <strong>{t('AlatRadione.povratNaslov')}</strong>
                <div style={{ display: 'flex', gap: 8, marginTop: 6, flexWrap: 'wrap' }}>
                  <div style={{ flex: '2 1 180px', minWidth: 0 }}>
                    <label>{t('AlatRadione.stoNapravljeno')}</label>
                    <input className="pretraga-input" value={povrat.sto} autoFocus placeholder={t('AlatRadione.primjerNapravljeno')}
                      onChange={(e) => setPovrat({ ...povrat, sto: e.target.value })} />
                  </div>
                  <div style={{ flex: '1 1 140px', minWidth: 0 }}>
                    <label>{t('AlatRadione.datumPovrata')}</label>
                    <input className="pretraga-input" type="date" max={danas()} min={a.na_popravku?.poslano || undefined} value={povrat.datum}
                      onChange={(e) => setPovrat({ ...povrat, datum: e.target.value })} />
                  </div>
                </div>
                <div className="btn-red" style={{ marginTop: 8 }}>
                  <button className="btn mali" disabled={radi === a.id} onClick={() => spremiPovrat(a)}>{radi === a.id ? t('AlatRadione.spremam') : t('AlatRadione.spremi')}</button>
                  <button className="btn mali sekund" onClick={() => setPovrat(null)}>{t('AlatRadione.odustani')}</button>
                </div>
              </div>
            )}

            <div style={{ display: 'flex', gap: 6, marginTop: 8, flexWrap: 'wrap' }}>
              {a.aktivan && !a.na_popravku && popravak?.id !== a.id && (
                <button className="btn mali sekund" onClick={() => { setPovrat(null); setPopravak({ id: a.id, opis: '', serviser: '', datum: danas() }); setPoruka('') }}>{t('AlatRadione.naPopravak')}</button>
              )}
              {a.aktivan && a.na_popravku && povrat?.id !== a.id && (
                <button className="btn mali" onClick={() => { setPopravak(null); setPovrat({ id: a.id, sto: '', datum: danas() }); setPoruka('') }}>{t('AlatRadione.popravljeno')}</button>
              )}
              <button className="btn mali sekund" onClick={() => prikaziPopravke(a)}>{popravci[a.id] ? t('AlatRadione.sakrijPopravke') : t('AlatRadione.popravci', { n: a.broj_popravaka })}</button>
              {a.aktivan && uredi?.id !== a.id && (
                <button className="btn mali sekund" onClick={() => setUredi({ id: a.id, naziv: a.naziv, napomena: a.napomena || '' })}>{t('AlatRadione.uredi')}</button>
              )}
              {!a.aktivan && <button className="btn mali sekund" onClick={() => naPopis(a)}>{t('AlatRadione.vratiNaPopis')}</button>}
            </div>

            {popravci[a.id] && (
              popravci[a.id].length === 0 ? <div className="meta" style={{ marginTop: 6 }}>{t('AlatRadione.nemaPopravaka')}</div> : (
                <div style={{ marginTop: 6, borderTop: '1px solid var(--rub)', paddingTop: 6 }}>
                  {popravci[a.id].map((p) => (
                    <div key={p.id} className="meta" style={{ padding: '4px 0', overflowWrap: 'anywhere' }}>
                      <strong style={{ color: '#334155' }}>
                        {t('AlatRadione.popravakRed', { od: hrDatum(p.poslano), do: p.vraceno ? hrDatum(p.vraceno) : t('AlatRadione.josNaPopravku') })}
                      </strong>
                      {' — '}{p.opis}
                      {p.serviser ? ` · ${t('AlatRadione.kodServisera', { serviser: p.serviser })}` : ''}
                      {p.sto_napravljeno ? ` · ✅ ${p.sto_napravljeno}` : ''}
                      {p.upisao ? ` · ${t('AlatRadione.upisao', { ime: p.upisao })}` : ''}
                    </div>
                  ))}
                </div>
              )
            )}
          </div>
        ))}

      {povecana && (
        <div onClick={() => setPovecana(null)} role="button"
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.85)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
          <img src={medijUrl(povecana)} alt="" style={{ maxWidth: '100%', maxHeight: '100%', borderRadius: 8 }} />
        </div>
      )}
    </div>
  )
}
