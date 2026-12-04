import { useEffect, useMemo, useRef, useState } from 'react'
import { api, medijUrl } from './api'
import { Spinner, Prazno } from './ui'
import { useT } from './i18n'

// SPECIJALNI ALAT — popis specijalnog alata radione sa slikama; uz svaki alat bira se
// radnik koji ga je privremeno uzeo. Vrijeme uzimanja i vraćanja upisuje se SAMO
// (trenutak klika), a „🕘 Povijest" pokazuje tko je i kada alat uzimao i vraćao
// (WhatsApp prijava Veljka #539, 04.12.2026.).

// ISO → „04.12.2026. 09:15" (lokalno vrijeme mobitela)
const hrVrijeme = (s) => {
  if (!s) return '—'
  const d = new Date(s)
  if (Number.isNaN(d.getTime())) return '—'
  const p = (n) => String(n).padStart(2, '0')
  return `${p(d.getDate())}.${p(d.getMonth() + 1)}.${d.getFullYear()}. ${p(d.getHours())}:${p(d.getMinutes())}`
}
// Koliko dugo je alat kod radnika („2 d 3 h", „45 min")
const trajanje = (od, do_) => {
  const ms = (do_ ? new Date(do_) : new Date()) - new Date(od)
  if (!(ms >= 0)) return ''
  const min = Math.floor(ms / 60000)
  if (min < 60) return `${min} min`
  const h = Math.floor(min / 60)
  if (h < 24) return `${h} h ${min % 60} min`
  return `${Math.floor(h / 24)} d ${h % 24} h`
}
const bezKvacica = (s) => String(s || '').toLowerCase().replace(/đ/g, 'd').normalize('NFD').replace(/[̀-ͯ]/g, '')

export default function SpecijalniAlat({ radnici }) {
  const { t } = useT()
  const [alati, setAlati] = useState(null)
  const [svi, setSvi] = useState(false)          // i alat maknut s popisa
  const [filter, setFilter] = useState('sve')    // sve | slobodno | kod_radnika
  const [trazi, setTrazi] = useState('')
  const [novo, setNovo] = useState(null)         // obrazac za novi alat
  const [uredi, setUredi] = useState(null)       // { id, naziv, napomena }
  const [povijest, setPovijest] = useState({})   // alat_id → popis posudbi
  const [radi, setRadi] = useState(null)         // id alata na kojem traje spremanje
  const [poruka, setPoruka] = useState('')
  const [greska, setGreska] = useState('')
  const [povecana, setPovecana] = useState(null)
  const kameraRef = useRef(null)
  const zamjenaRef = useRef(null)
  const zamjenaId = useRef(null)

  const ucitaj = (s = svi) => api.specijalniAlat(s)
    .then((x) => { setAlati(x); setGreska('') })
    .catch((e) => setGreska(e.message || t('SpecijalniAlat.greska')))
  useEffect(() => { ucitaj(svi) }, [svi])

  const zamijeni = (a) => setAlati((lst) => (lst || []).map((x) => (x.id === a.id ? a : x)))
  const osvjeziPovijest = (id) => {
    if (!povijest[id]) return
    api.povijestSpecijalnogAlata(id).then((p) => setPovijest((s) => ({ ...s, [id]: p }))).catch(() => {})
  }
  const greskaPoruka = (e) => setPoruka('⚠ ' + (e.message || t('SpecijalniAlat.greska')))

  const vidljivi = useMemo(() => {
    const q = bezKvacica(trazi).trim()
    return (alati || []).filter((a) => {
      if (filter === 'slobodno' && a.kod) return false
      if (filter === 'kod_radnika' && !a.kod) return false
      return !q || bezKvacica(`${a.naziv} ${a.napomena || ''} ${a.kod?.radnik_ime || ''}`).includes(q)
    })
  }, [alati, filter, trazi])
  const kodRadnika = (alati || []).filter((a) => a.kod).length

  const spremiNovi = async () => {
    if (!novo.naziv.trim()) { setPoruka('⚠ ' + t('SpecijalniAlat.upisiNaziv')); return }
    setRadi('novo'); setPoruka('')
    const fd = new FormData()
    fd.append('naziv', novo.naziv.trim())
    if (novo.napomena.trim()) fd.append('napomena', novo.napomena.trim())
    if (novo.slika) fd.append('slika', novo.slika)
    try {
      await api.dodajSpecijalniAlat(fd)
      setNovo(null)
      setPoruka(t('SpecijalniAlat.dodano'))
      await ucitaj()
    } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const spremiUredeno = async () => {
    if (!uredi.naziv.trim()) { setPoruka('⚠ ' + t('SpecijalniAlat.upisiNaziv')); return }
    setRadi(uredi.id); setPoruka('')
    const fd = new FormData()
    fd.append('naziv', uredi.naziv.trim())
    fd.append('napomena', uredi.napomena.trim())
    try { zamijeni(await api.urediSpecijalniAlat(uredi.id, fd)); setUredi(null) } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  // Odabir radnika u padajućem izborniku = radnik je uzeo alat (vrijeme se upiše samo).
  const odaberiRadnika = async (a, vrijednost) => {
    const rid = parseInt(vrijednost, 10)
    if (!rid) { vrati(a); return }
    setRadi(a.id); setPoruka('')
    try {
      const n = await api.uzmiSpecijalniAlat(a.id, rid)
      zamijeni(n)
      setPoruka(t('SpecijalniAlat.uzeo', { radnik: n.kod?.radnik_ime || '', naziv: a.naziv }))
      osvjeziPovijest(a.id)
    } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const vrati = async (a) => {
    if (!a.kod) return
    if (!window.confirm(t('SpecijalniAlat.potvrdiVraceno', { naziv: a.naziv, radnik: a.kod.radnik_ime }))) return
    setRadi(a.id); setPoruka('')
    try {
      zamijeni(await api.vratiSpecijalniAlat(a.id))
      setPoruka(t('SpecijalniAlat.vracenoPoruka', { naziv: a.naziv }))
      osvjeziPovijest(a.id)
    } catch (e) { greskaPoruka(e) }
    setRadi(null)
  }

  const prikaziPovijest = async (a) => {
    if (povijest[a.id]) { setPovijest((s) => { const n = { ...s }; delete n[a.id]; return n }); return }
    try {
      const p = await api.povijestSpecijalnogAlata(a.id)
      setPovijest((s) => ({ ...s, [a.id]: p }))
    } catch (e) { greskaPoruka(e) }
  }

  const makni = async (a) => {
    if (!window.confirm(t('SpecijalniAlat.potvrdiMakni', { naziv: a.naziv }))) return
    try {
      const n = await api.makniSpecijalniAlat(a.id)
      if (svi) zamijeni(n); else setAlati((lst) => (lst || []).filter((x) => x.id !== a.id))
      setUredi(null)
    } catch (e) { greskaPoruka(e) }
  }

  const naPopis = async (a) => {
    try { zamijeni(await api.vratiNaPopisSpecijalniAlat(a.id)) } catch (e) { greskaPoruka(e) }
  }

  const zamijeniSliku = async (e) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f || !zamjenaId.current) return
    const fd = new FormData()
    fd.append('slika', f)
    try {
      zamijeni(await api.slikaSpecijalnogAlata(zamjenaId.current, fd))
      setPoruka(t('SpecijalniAlat.slikaSpremljena'))
    } catch (er) { greskaPoruka(er) }
  }

  return (
    <div>
      <input ref={zamjenaRef} type="file" accept="image/*" capture="environment" onChange={zamijeniSliku} style={{ display: 'none' }} />
      <p className="meta" style={{ marginTop: 0 }}>{t('SpecijalniAlat.opis')}</p>

      {novo ? (
        <div className="karta" style={{ marginBottom: 12 }}>
          <h3>{t('SpecijalniAlat.noviAlat')}</h3>
          <label style={{ marginTop: 6 }}>{t('SpecijalniAlat.naziv')}</label>
          <input className="pretraga-input" value={novo.naziv} autoFocus
            onChange={(e) => setNovo({ ...novo, naziv: e.target.value })} placeholder={t('SpecijalniAlat.primjerNaziva')} />
          <label style={{ marginTop: 8 }}>{t('SpecijalniAlat.napomena')}</label>
          <input className="pretraga-input" value={novo.napomena}
            onChange={(e) => setNovo({ ...novo, napomena: e.target.value })} placeholder={t('SpecijalniAlat.primjerNapomene')} />
          <input ref={kameraRef} type="file" accept="image/*" capture="environment" style={{ display: 'none' }}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) setNovo((n) => ({ ...n, slika: f })) }} />
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 10, flexWrap: 'wrap' }}>
            <button type="button" className="btn mali sekund" onClick={() => kameraRef.current?.click()}>
              {novo.slika ? t('SpecijalniAlat.slikajPonovno') : t('SpecijalniAlat.slikaj')}
            </button>
            {novo.slika && (
              <img src={URL.createObjectURL(novo.slika)} alt="" style={{ width: 64, height: 64, objectFit: 'cover', borderRadius: 8 }} />
            )}
          </div>
          <div className="btn-red" style={{ marginTop: 10 }}>
            <button className="btn mali" disabled={radi === 'novo'} onClick={spremiNovi}>{radi === 'novo' ? t('SpecijalniAlat.spremam') : t('SpecijalniAlat.spremi')}</button>
            <button className="btn mali sekund" onClick={() => setNovo(null)}>{t('SpecijalniAlat.odustani')}</button>
          </div>
        </div>
      ) : (
        <button className="btn mali" style={{ marginBottom: 10 }}
          onClick={() => { setNovo({ naziv: '', napomena: '', slika: null }); setPoruka('') }}>{t('SpecijalniAlat.dodaj')}</button>
      )}

      {poruka && <div className={poruka.startsWith('⚠') ? 'greska' : 'meta'} style={{ marginBottom: 8, color: poruka.startsWith('⚠') ? undefined : '#1f8a5b' }}>{poruka}</div>}

      <input className="pretraga-input" style={{ marginBottom: 8 }} placeholder={t('SpecijalniAlat.trazi')}
        value={trazi} onChange={(e) => setTrazi(e.target.value)} />
      <div className="vz-filteri">
        <button className={'vz-fil' + (filter === 'sve' ? ' akt' : '')} onClick={() => setFilter('sve')}>{t('SpecijalniAlat.fSve')}</button>
        <button className={'vz-fil' + (filter === 'slobodno' ? ' akt' : '')} onClick={() => setFilter('slobodno')}>{t('SpecijalniAlat.fSlobodno')}</button>
        <button className={'vz-fil' + (filter === 'kod_radnika' ? ' akt' : '')} onClick={() => setFilter('kod_radnika')}>{t('SpecijalniAlat.fKodRadnika', { n: kodRadnika })}</button>
        <button className={'vz-fil' + (svi ? ' akt' : '')} onClick={() => setSvi(!svi)}>{t('SpecijalniAlat.fMaknuti')}</button>
      </div>

      {greska ? <div className="greska">{greska}</div>
        : alati === null ? <Spinner />
        : vidljivi.length === 0 ? <Prazno emo="🛠" tekst={(alati || []).length ? t('SpecijalniAlat.nistaNadjeno') : t('SpecijalniAlat.prazno')} />
        : vidljivi.map((a) => (
          <div key={a.id} className="karta" style={{ opacity: a.aktivan ? 1 : 0.6 }}>
            <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start' }}>
              {a.slika ? (
                <img src={medijUrl(a.slika)} alt={a.naziv} onClick={() => setPovecana(a.slika)}
                  style={{ width: 80, height: 80, objectFit: 'cover', borderRadius: 8, cursor: 'zoom-in', flexShrink: 0 }} />
              ) : (
                <button type="button" className="btn mali sekund" title={t('SpecijalniAlat.dodajSliku')}
                  onClick={() => { zamjenaId.current = a.id; zamjenaRef.current?.click() }}
                  style={{ width: 80, height: 80, flexShrink: 0, fontSize: 26, padding: 0 }}>📷</button>
              )}
              <div style={{ flex: 1, minWidth: 0 }}>
                {uredi?.id === a.id ? (
                  <div>
                    <input className="pretraga-input" value={uredi.naziv} autoFocus
                      onChange={(e) => setUredi({ ...uredi, naziv: e.target.value })} />
                    <input className="pretraga-input" style={{ marginTop: 6 }} value={uredi.napomena} placeholder={t('SpecijalniAlat.napomena')}
                      onChange={(e) => setUredi({ ...uredi, napomena: e.target.value })} />
                    <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
                      <button className="btn mali" disabled={radi === a.id} onClick={spremiUredeno}>{t('SpecijalniAlat.spremi')}</button>
                      <button className="btn mali sekund" onClick={() => setUredi(null)}>{t('SpecijalniAlat.odustani')}</button>
                      {a.slika && <button className="btn mali sekund" onClick={() => { zamjenaId.current = a.id; zamjenaRef.current?.click() }}>{t('SpecijalniAlat.novaSlika')}</button>}
                      {a.aktivan && <button className="btn mali sekund" onClick={() => makni(a)}>{t('SpecijalniAlat.makni')}</button>}
                    </div>
                  </div>
                ) : (
                  <>
                    <h3 style={{ margin: 0, overflowWrap: 'anywhere' }}>{a.naziv}</h3>
                    {a.napomena && <div className="meta" style={{ overflowWrap: 'anywhere' }}>{a.napomena}</div>}
                  </>
                )}
                {!a.aktivan ? (
                  <div className="meta" style={{ marginTop: 4 }}>{t('SpecijalniAlat.maknut')}</div>
                ) : a.kod ? (
                  <div style={{ marginTop: 4, color: '#b45309', fontWeight: 600 }}>
                    🟠 {t('SpecijalniAlat.kod', { radnik: a.kod.radnik_ime })}
                    <div className="meta" style={{ fontWeight: 400 }}>
                      {t('SpecijalniAlat.uzetoU', { vrijeme: hrVrijeme(a.kod.uzeto) })} · {trajanje(a.kod.uzeto)}
                    </div>
                  </div>
                ) : (
                  <div style={{ marginTop: 4, color: '#1f8a5b', fontWeight: 600 }}>🟢 {t('SpecijalniAlat.uRadioni')}</div>
                )}
              </div>
            </div>

            {a.aktivan && (
              <div style={{ display: 'flex', gap: 6, marginTop: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                <select className="pretraga-input" style={{ flex: '1 1 180px', minWidth: 0, margin: 0 }}
                  aria-label={t('SpecijalniAlat.uzeoRadnik')}
                  disabled={radi === a.id || !radnici}
                  value={a.kod?.radnik_id ? String(a.kod.radnik_id) : ''}
                  onChange={(e) => odaberiRadnika(a, e.target.value)}>
                  <option value="">{a.kod ? t('SpecijalniAlat.opcijaVrati') : t('SpecijalniAlat.opcijaUzeo')}</option>
                  {a.kod?.radnik_id && !(radnici || []).some((r) => r.id === a.kod.radnik_id) && (
                    <option value={String(a.kod.radnik_id)}>{a.kod.radnik_ime}</option>
                  )}
                  {(radnici || []).map((r) => <option key={r.id} value={String(r.id)}>{r.ime}</option>)}
                </select>
                {a.kod && <button className="btn mali sekund" disabled={radi === a.id} onClick={() => vrati(a)}>{t('SpecijalniAlat.vraceno')}</button>}
              </div>
            )}
            <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
              <button className="btn mali sekund" onClick={() => prikaziPovijest(a)}>{povijest[a.id] ? t('SpecijalniAlat.sakrijPovijest') : t('SpecijalniAlat.povijest')}</button>
              {a.aktivan && uredi?.id !== a.id && (
                <button className="btn mali sekund" onClick={() => setUredi({ id: a.id, naziv: a.naziv, napomena: a.napomena || '' })}>{t('SpecijalniAlat.uredi')}</button>
              )}
              {!a.aktivan && <button className="btn mali sekund" onClick={() => naPopis(a)}>{t('SpecijalniAlat.vratiNaPopis')}</button>}
            </div>

            {povijest[a.id] && (
              povijest[a.id].length === 0 ? <div className="meta" style={{ marginTop: 6 }}>{t('SpecijalniAlat.nemaPovijesti')}</div> : (
                <div style={{ marginTop: 6, borderTop: '1px solid var(--rub)', paddingTop: 6 }}>
                  {povijest[a.id].map((p) => (
                    <div key={p.id} className="meta" style={{ padding: '3px 0' }}>
                      <strong style={{ color: '#334155' }}>{p.radnik_ime}</strong>{' — '}
                      {t('SpecijalniAlat.uzeto')} {hrVrijeme(p.uzeto)}{' · '}
                      {p.vraceno ? `${t('SpecijalniAlat.vracenoU')} ${hrVrijeme(p.vraceno)} (${trajanje(p.uzeto, p.vraceno)})` : t('SpecijalniAlat.josKodRadnika')}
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
