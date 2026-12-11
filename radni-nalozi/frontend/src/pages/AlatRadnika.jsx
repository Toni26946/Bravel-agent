import { useEffect, useMemo, useRef, useState } from 'react'
import Layout from '../Layout'
import { api, medijUrl } from '../api'
import { Spinner, Prazno } from '../ui'
import { useT } from '../i18n'
import SpecijalniAlat from '../SpecijalniAlat'
import AlatRadione from '../AlatRadione'

// ALAT RADNIKA — kod svakog radnika se vidi koji je alat zadužio i kada, sa slikom
// svakog alata (WhatsApp prijava Veljka #490, 30.11.2026.). Kad radnik vrati alat,
// stisne se „Vraćeno" i stavka prelazi u povijest (ništa se ne briše).

const danas = () => {
  const x = new Date()
  return `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, '0')}-${String(x.getDate()).padStart(2, '0')}`
}
// „2026-11-30" → „30.11.2026."
const hrDatum = (s) => {
  const m = String(s || '').match(/^(\d{4})-(\d{2})-(\d{2})/)
  return m ? `${m[3]}.${m[2]}.${m[1]}.` : '—'
}
const bezKvacica = (s) => String(s || '').toLowerCase().replace(/đ/g, 'd').normalize('NFD').replace(/[̀-ͯ]/g, '')
// Zadnja odabrana kartica (po radniku / specijalni alat) — samo udobnost, pamti se lokalno.
const KARTICA_KLJUC = 'alatRadnika.kartica'
const procitajKarticu = () => { try { const k = localStorage.getItem(KARTICA_KLJUC); return ['specijalni', 'radiona'].includes(k) ? k : 'radnici' } catch { return 'radnici' } }
const PRAZNO = () => ({ naziv: '', kolicina: 1, datum: danas(), napomena: '', slika: null })

export default function AlatRadnika() {
  const { t } = useT()
  const [radnici, setRadnici] = useState(null)
  const [radnikId, setRadnikId] = useState(null)
  const [stavke, setStavke] = useState(null)
  const [povijest, setPovijest] = useState(false)
  const [trazi, setTrazi] = useState('')
  const [novo, setNovo] = useState(null)       // obrazac za novo zaduženje (null = zatvoren)
  const [sprema, setSprema] = useState(false)
  const [poruka, setPoruka] = useState('')
  const [greska, setGreska] = useState('')
  const [povecana, setPovecana] = useState(null) // slika preko cijelog ekrana
  const [kartica, setKartica] = useState(procitajKarticu) // 'radnici' | 'specijalni' (#539) | 'radiona' (#720)
  const kameraRef = useRef(null)
  const zamjenaRef = useRef(null)
  const zamjenaId = useRef(null)

  const ucitajRadnike = () => api.alatRadnici()
    .then((x) => { setRadnici(x); setGreska('') })
    .catch((e) => setGreska(e.message || t('AlatRadnika.greska')))
  const ucitajStavke = (id = radnikId, sve = povijest) => {
    if (!id) { setStavke(null); return Promise.resolve() }
    return api.alatRadnika(id, sve).then(setStavke).catch((e) => setGreska(e.message || t('AlatRadnika.greska')))
  }
  useEffect(() => { ucitajRadnike() }, [])
  useEffect(() => { setStavke(null); ucitajStavke(radnikId, povijest) }, [radnikId, povijest])

  const radnik = (radnici || []).find((r) => r.id === radnikId)
  const vidljiviRadnici = useMemo(() => {
    const q = bezKvacica(trazi).trim()
    return (radnici || []).filter((r) => !q || bezKvacica(`${r.ime} ${r.funkcija || ''}`).includes(q))
  }, [radnici, trazi])

  const odaberi = (id) => { setRadnikId(id); setNovo(null); setPoruka(''); window.scrollTo({ top: 0, behavior: 'smooth' }) }

  const spremi = async () => {
    if (!novo.naziv.trim()) { setPoruka('⚠ ' + t('AlatRadnika.upisiNaziv')); return }
    setSprema(true); setPoruka('')
    const fd = new FormData()
    fd.append('radnik_id', String(radnikId))
    fd.append('naziv', novo.naziv.trim())
    fd.append('kolicina', String(Math.max(1, parseInt(novo.kolicina, 10) || 1)))
    if (novo.datum) fd.append('datum', novo.datum)
    if (novo.napomena.trim()) fd.append('napomena', novo.napomena.trim())
    if (novo.slika) fd.append('slika', novo.slika)
    try {
      await api.zaduziAlat(fd)
      setNovo(null)
      setPoruka(t('AlatRadnika.spremljeno'))
      await Promise.all([ucitajStavke(), ucitajRadnike()])
    } catch (e) { setPoruka('⚠ ' + (e.message || t('AlatRadnika.greska'))) }
    setSprema(false)
  }

  const vrati = async (s) => {
    if (!window.confirm(t('AlatRadnika.potvrdiVraceno', { naziv: s.naziv }))) return
    try {
      await api.razduziAlat(s.id)
      setPoruka(t('AlatRadnika.vracenoPoruka', { naziv: s.naziv }))
      await Promise.all([ucitajStavke(), ucitajRadnike()])
    } catch (e) { setPoruka('⚠ ' + (e.message || t('AlatRadnika.greska'))) }
  }

  const ponisti = async (s) => {
    try {
      await api.ponistiRazduzenjeAlata(s.id)
      await Promise.all([ucitajStavke(), ucitajRadnike()])
    } catch (e) { setPoruka('⚠ ' + (e.message || t('AlatRadnika.greska'))) }
  }

  const zamijeniSliku = async (e) => {
    const f = e.target.files?.[0]
    e.target.value = ''
    if (!f || !zamjenaId.current) return
    const fd = new FormData()
    fd.append('slika', f)
    try {
      await api.slikaAlata(zamjenaId.current, fd)
      setPoruka(t('AlatRadnika.slikaSpremljena'))
      await ucitajStavke()
    } catch (er) { setPoruka('⚠ ' + (er.message || t('AlatRadnika.greska'))) }
  }

  const aktivnih = (stavke || []).filter((s) => s.aktivan).length

  const promijeniKarticu = (k) => {
    setKartica(k)
    try { localStorage.setItem(KARTICA_KLJUC, k) } catch { /* privatni prozor — nije bitno */ }
  }
  // Prekidač između alata po radniku i popisa specijalnog alata (#539).
  const kartice = (
    <div className="vz-filteri" style={{ marginBottom: 12 }}>
      <button className={'vz-fil' + (kartica === 'radnici' ? ' akt' : '')} onClick={() => promijeniKarticu('radnici')}>{t('SpecijalniAlat.tabRadnici')}</button>
      <button className={'vz-fil' + (kartica === 'specijalni' ? ' akt' : '')} onClick={() => promijeniKarticu('specijalni')}>{t('SpecijalniAlat.tab')}</button>
      <button className={'vz-fil' + (kartica === 'radiona' ? ' akt' : '')} onClick={() => promijeniKarticu('radiona')}>{t('AlatRadione.tab')}</button>
    </div>
  )

  // --- Specijalni alat (privremeno zaduživanje) --------------------------------
  if (!radnikId && kartica === 'specijalni') {
    return (
      <Layout naslov={t('AlatRadnika.naslov')}>
        {kartice}
        <SpecijalniAlat radnici={radnici} />
      </Layout>
    )
  }

  // --- Alat radione (svakodnevni alat + popravci, #720) ----------------------
  if (!radnikId && kartica === 'radiona') {
    return (
      <Layout naslov={t('AlatRadnika.naslov')}>
        {kartice}
        <AlatRadione />
      </Layout>
    )
  }

  // --- Popis radnika ---------------------------------------------------------
  if (!radnikId) {
    return (
      <Layout naslov={t('AlatRadnika.naslov')}>
        {kartice}
        <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('AlatRadnika.opis')}</p>
        <input className="pretraga-input" style={{ marginBottom: 10 }} placeholder={t('AlatRadnika.traziRadnika')}
          value={trazi} onChange={(e) => setTrazi(e.target.value)} />
        {greska ? <div className="greska">{greska}</div>
          : radnici === null ? <Spinner />
          : vidljiviRadnici.length === 0 ? <Prazno emo="👷" tekst={t('AlatRadnika.nemaRadnika')} />
          : vidljiviRadnici.map((r) => (
            <button key={r.id} type="button" className="karta" onClick={() => odaberi(r.id)}
              style={{ display: 'flex', width: '100%', textAlign: 'left', alignItems: 'center', justifyContent: 'space-between', gap: 8, cursor: 'pointer', font: 'inherit', color: 'inherit' }}>
              <span>
                <strong>{r.ime}</strong>
                {r.funkcija && <span className="meta"> · {r.funkcija}</span>}
              </span>
              <span className="meta" style={{ flexShrink: 0 }}>
                {r.aktivnih ? t('AlatRadnika.drziAlata', { n: r.aktivnih }) : t('AlatRadnika.nemaAlata')} ›
              </span>
            </button>
          ))}
      </Layout>
    )
  }

  // --- Alat jednog radnika ---------------------------------------------------
  const akcija = (
    <button className="btn mali" onClick={() => { setNovo(PRAZNO()); setPoruka('') }}>{t('AlatRadnika.zaduzi')}</button>
  )
  return (
    <Layout naslov={radnik ? radnik.ime : t('AlatRadnika.naslov')} nazad={() => setRadnikId(null)} akcija={akcija}>
      <input ref={zamjenaRef} type="file" accept="image/*" capture="environment" onChange={zamijeniSliku} style={{ display: 'none' }} />

      {novo && (
        <div className="karta" style={{ marginBottom: 12 }}>
          <h3>{t('AlatRadnika.novoZaduzenje')}</h3>
          <label style={{ marginTop: 6 }}>{t('AlatRadnika.nazivAlata')}</label>
          <input className="pretraga-input" value={novo.naziv} autoFocus
            onChange={(e) => setNovo({ ...novo, naziv: e.target.value })} placeholder={t('AlatRadnika.primjerNaziva')} />
          <div style={{ display: 'flex', gap: 8, marginTop: 8, flexWrap: 'wrap' }}>
            <div style={{ flex: '1 1 90px' }}>
              <label>{t('AlatRadnika.kolicina')}</label>
              <input className="pretraga-input" type="number" min="1" inputMode="numeric" value={novo.kolicina}
                onChange={(e) => setNovo({ ...novo, kolicina: e.target.value })} />
            </div>
            <div style={{ flex: '2 1 150px' }}>
              <label>{t('AlatRadnika.datumZaduzenja')}</label>
              <input className="pretraga-input" type="date" value={novo.datum}
                onChange={(e) => setNovo({ ...novo, datum: e.target.value })} />
            </div>
          </div>
          <label style={{ marginTop: 8 }}>{t('AlatRadnika.napomena')}</label>
          <input className="pretraga-input" value={novo.napomena}
            onChange={(e) => setNovo({ ...novo, napomena: e.target.value })} placeholder={t('AlatRadnika.primjerNapomene')} />
          <input ref={kameraRef} type="file" accept="image/*" capture="environment" style={{ display: 'none' }}
            onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ''; if (f) setNovo((n) => ({ ...n, slika: f })) }} />
          <div style={{ display: 'flex', gap: 10, alignItems: 'center', marginTop: 10, flexWrap: 'wrap' }}>
            <button type="button" className="btn mali sekund" onClick={() => kameraRef.current?.click()}>
              {novo.slika ? t('AlatRadnika.slikajPonovno') : t('AlatRadnika.slikaj')}
            </button>
            {novo.slika && (
              <img src={URL.createObjectURL(novo.slika)} alt="" style={{ width: 64, height: 64, objectFit: 'cover', borderRadius: 8 }} />
            )}
          </div>
          <div className="btn-red" style={{ marginTop: 10 }}>
            <button className="btn mali" disabled={sprema} onClick={spremi}>{sprema ? t('AlatRadnika.spremam') : t('AlatRadnika.spremi')}</button>
            <button className="btn mali sekund" onClick={() => setNovo(null)}>{t('AlatRadnika.odustani')}</button>
          </div>
        </div>
      )}

      {poruka && <div className={poruka.startsWith('⚠') ? 'greska' : 'meta'} style={{ marginBottom: 8, color: poruka.startsWith('⚠') ? undefined : '#1f8a5b' }}>{poruka}</div>}

      <div className="vz-filteri">
        <button className={'vz-fil' + (!povijest ? ' akt' : '')} onClick={() => setPovijest(false)}>{t('AlatRadnika.kodRadnika')}</button>
        <button className={'vz-fil' + (povijest ? ' akt' : '')} onClick={() => setPovijest(true)}>{t('AlatRadnika.sveIPovijest')}</button>
      </div>

      {greska ? <div className="greska">{greska}</div>
        : stavke === null ? <Spinner />
        : stavke.length === 0 ? <Prazno emo="🧰" tekst={t('AlatRadnika.nemaZaduzenog')} />
        : stavke.map((s) => (
          <div key={s.id} className="karta" style={{ display: 'flex', gap: 10, alignItems: 'flex-start', opacity: s.aktivan ? 1 : 0.6 }}>
            {s.slika ? (
              <img src={medijUrl(s.slika)} alt={s.naziv} onClick={() => setPovecana(s.slika)}
                style={{ width: 72, height: 72, objectFit: 'cover', borderRadius: 8, cursor: 'zoom-in', flexShrink: 0 }} />
            ) : (
              <button type="button" className="btn mali sekund" title={t('AlatRadnika.dodajSliku')}
                onClick={() => { zamjenaId.current = s.id; zamjenaRef.current?.click() }}
                style={{ width: 72, height: 72, flexShrink: 0, fontSize: 24, padding: 0 }}>📷</button>
            )}
            <div style={{ flex: 1, minWidth: 0 }}>
              <h3 style={{ margin: 0, overflowWrap: 'anywhere' }}>{s.naziv}{s.kolicina > 1 ? ` × ${s.kolicina}` : ''}</h3>
              <div className="meta">{t('AlatRadnika.zaduzenoDana', { datum: hrDatum(s.datum_zaduzenja) })}{s.zaduzio ? ` · ${s.zaduzio}` : ''}</div>
              {!s.aktivan && <div className="meta">{t('AlatRadnika.vracenoDana', { datum: hrDatum(s.datum_razduzenja) })}{s.razduzio ? ` · ${s.razduzio}` : ''}</div>}
              {s.napomena && <div className="meta" style={{ overflowWrap: 'anywhere' }}>{s.napomena}</div>}
              <div style={{ display: 'flex', gap: 6, marginTop: 6, flexWrap: 'wrap' }}>
                {s.aktivan ? (
                  <button className="btn mali sekund" onClick={() => vrati(s)}>{t('AlatRadnika.vraceno')}</button>
                ) : (
                  <button className="btn mali sekund" onClick={() => ponisti(s)}>{t('AlatRadnika.ponistiVraceno')}</button>
                )}
                {s.slika && (
                  <button className="btn mali sekund" onClick={() => { zamjenaId.current = s.id; zamjenaRef.current?.click() }}>{t('AlatRadnika.novaSlika')}</button>
                )}
              </div>
            </div>
          </div>
        ))}
      {stavke && !greska && <p className="meta">{t('AlatRadnika.ukupnoKod', { n: aktivnih })}</p>}

      {povecana && (
        <div onClick={() => setPovecana(null)} role="button"
          style={{ position: 'fixed', inset: 0, background: 'rgba(0,0,0,.85)', zIndex: 1000, display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16 }}>
          <img src={medijUrl(povecana)} alt="" style={{ maxWidth: '100%', maxHeight: '100%', borderRadius: 8 }} />
        </div>
      )}
    </Layout>
  )
}
