import { useEffect, useMemo, useRef, useState } from 'react'
import Layout from '../Layout'
import { api, medijUrl } from '../api'
import { MikrofonGumb, Prazno, Spinner, datum } from '../ui'
import { useT } from '../i18n'
import GlasovnaSteta from '../GlasovnaSteta'
import ZadnjiVozac from '../ZadnjiVozac'

// Formatiranje eura (približno — cijele brojke).
function eur(n) {
  const v = Math.round(Number(n) || 0)
  try {
    return v.toLocaleString('hr-HR', { style: 'currency', currency: 'EUR', maximumFractionDigits: 0 })
  } catch (_) {
    return `${v} €`
  }
}

export default function Steta() {
  const { t } = useT()
  const [lista, setLista] = useState(null)
  const [vozila, setVozila] = useState([])
  const [vozaci, setVozaci] = useState([])
  const [greska, setGreska] = useState('')
  const [otvori, setOtvori] = useState(false)
  const [urediId, setUrediId] = useState(0)

  const ucitaj = () => api.stete().then(setLista).catch((e) => setGreska(e.message))
  useEffect(() => {
    ucitaj()
    api.vozila().then(setVozila).catch(() => {})
    api.korisnici('vozac').then(setVozaci).catch(() => {})
  }, [])

  const ukupno = useMemo(() => (lista || []).reduce((s, x) => s + (x.procjena || 0), 0), [lista])

  // Zbroj po vozaču (za odgovornost) — najveći prvi.
  const poVozacu = useMemo(() => {
    const m = new Map()
    for (const s of lista || []) {
      const ime = s.vozac?.ime || t('Steta.bezVozaca')
      m.set(ime, (m.get(ime) || 0) + (s.procjena || 0))
    }
    return [...m.entries()].sort((a, b) => b[1] - a[1])
  }, [lista, t])

  const obrisi = async (s) => {
    if (!window.confirm(t('steta.obrisati'))) return
    try { await api.obrisiStetu(s.id); ucitaj() } catch (e) { setGreska(e.message) }
  }

  if (lista === null) return <Layout naslov={t('tab.steta')}><Spinner /></Layout>

  return (
    <Layout naslov={t('tab.steta')}>
      {greska && <div className="greska">{greska}</div>}

      {/* Ukupno + razrada po vozaču */}
      <div className="karta steta-total">
        <div className="iznos">{eur(ukupno)}</div>
        <div className="opis">{t('steta.ukupno')} · {lista.length} {t('steta.stavki')}</div>
      </div>
      {poVozacu.length > 0 && (
        <div className="karta">
          <div className="sekcija-naslov" style={{ margin: '0 0 6px' }}>{t('steta.poVozacu')}</div>
          {poVozacu.map(([ime, iznos]) => (
            <div key={ime} className="steta-stavka">
              <span>{ime}</span>
              <span className="c">{eur(iznos)}</span>
            </div>
          ))}
        </div>
      )}

      {!otvori && !urediId && <button className="btn" onClick={() => setOtvori(true)}>{t('steta.nova')}</button>}
      {otvori && (
        <StetaForma
          vozila={vozila}
          vozaci={vozaci}
          naGresku={setGreska}
          naSpremljeno={() => { setOtvori(false); ucitaj() }}
          naOdustani={() => setOtvori(false)}
        />
      )}

      {/* Popis šteta */}
      {lista.length === 0 && !otvori && <Prazno emo="💥" tekst={t('steta.prazno')} />}
      {lista.map((s) => (
        urediId === s.id ? (
          <StetaForma
            key={s.id}
            pocetna={s}
            vozila={vozila}
            vozaci={vozaci}
            naGresku={setGreska}
            naSpremljeno={() => { setUrediId(0); ucitaj() }}
            naOdustani={() => setUrediId(0)}
          />
        ) : (
          <div key={s.id} className="karta">
            <div className="naslov-red">
              <div>
                <h3 style={{ margin: 0 }}>🚚 {s.vozilo?.gb || t('steta.bezKamiona')}<ZadnjiVozac gb={s.vozilo?.gb} style={{ fontSize: 14 }} /></h3>
                {s.vozac && <p className="meta" style={{ margin: '4px 0 0' }}>🚛 {s.vozac.ime}</p>}
              </div>
              <span className="steta-iznos-veliki">{eur(s.procjena)}</span>
            </div>
            <p style={{ margin: '10px 0 0', whiteSpace: 'pre-wrap' }}>{s.opis}</p>

            {s.stavke && s.stavke.length > 0 && (
              <div style={{ marginTop: 10 }}>
                {s.stavke.map((st, i) => (
                  <div key={i} className="steta-stavka">
                    <span>{st.naziv}</span>
                    <span className="c">{eur(st.cijena)}</span>
                  </div>
                ))}
              </div>
            )}
            {s.obrazlozenje && <p className="meta" style={{ marginTop: 8, fontStyle: 'italic' }}>🤖 {s.obrazlozenje}</p>}

            <StetaFotke s={s} onPromjena={ucitaj} t={t} />

            <div className="naslov-red" style={{ marginTop: 12, alignItems: 'center' }}>
              <span className="meta">{s.kreirao?.ime} · {datum(s.kreiran)}</span>
              <div className="btn-red" style={{ margin: 0 }}>
                <button className="btn sekund mali" onClick={() => { setOtvori(false); setUrediId(s.id) }}>✏️ {t('steta.uredi')}</button>
                <button className="btn opasno mali" onClick={() => obrisi(s)}>{t('common.obrisi')}</button>
              </div>
            </div>
          </div>
        )
      ))}
    </Layout>
  )
}

// --- Forma: nova / uređivanje štete -----------------------------------------
function StetaFotke({ s, onPromjena, t }) {
  const fileRef = useRef(null)
  const [radi, setRadi] = useState(false)
  const fotke = s.fotografije || []

  const dodaj = async (e) => {
    const files = Array.from(e.target.files || [])
    if (!files.length) return
    setRadi(true)
    try {
      for (const f of files) {
        const fd = new FormData()
        fd.append('slika', f)
        await api.dodajStetaFoto(s.id, fd)
      }
      onPromjena()
    } catch (_) { /* tiho */ } finally {
      setRadi(false)
      if (fileRef.current) fileRef.current.value = ''
    }
  }
  const makni = async (fid) => {
    if (!window.confirm(t('steta.obrisiFoto'))) return
    try { await api.obrisiStetaFoto(s.id, fid); onPromjena() } catch (_) { /* tiho */ }
  }

  return (
    <div className="steta-fotke">
      <div className="steta-fotke-red">
        {fotke.map((f) => (
          <a key={f.id} href={medijUrl(f.putanja)} target="_blank" rel="noopener noreferrer" className="steta-foto">
            <img src={medijUrl(f.putanja)} alt="" loading="lazy" />
            <span className="steta-foto-x" title={t('common.obrisi')} onClick={(e) => { e.preventDefault(); makni(f.id) }}>×</span>
          </a>
        ))}
        <button type="button" className="steta-foto-dodaj" disabled={radi} onClick={() => fileRef.current?.click()}>
          <span className="sfd-ik">{radi ? '…' : '📷'}</span>
          <span className="sfd-txt">{t('steta.dodajFoto')}</span>
        </button>
      </div>
      <input ref={fileRef} type="file" accept="image/*" capture="environment" multiple
        style={{ display: 'none' }} onChange={dodaj} />
    </div>
  )
}

function StetaForma({ pocetna, vozila, vozaci, naSpremljeno, naOdustani, naGresku }) {
  const { t } = useT()
  const uredi = !!pocetna
  const [gb, setGb] = useState(pocetna?.vozilo?.gb || '')
  const [vozacId, setVozacId] = useState(pocetna?.vozac?.id ? String(pocetna.vozac.id) : '')
  const [opis, setOpis] = useState(pocetna?.opis || '')
  const [procjena, setProcjena] = useState(pocetna ? String(Math.round(pocetna.procjena || 0)) : '')
  const [stavke, setStavke] = useState(pocetna?.stavke ? pocetna.stavke.map((s) => ({ naziv: s.naziv, cijena: s.cijena })) : [])
  const [obrazlozenje, setObrazlozenje] = useState(pocetna?.obrazlozenje || '')
  const [aiRadi, setAiRadi] = useState(false)
  const [aiPoruka, setAiPoruka] = useState('')
  const [radi, setRadi] = useState(false)
  const [glasOtvoren, setGlasOtvoren] = useState(false)
  const [napomene, setNapomene] = useState([])

  const zbrojStavki = stavke.reduce((s, x) => s + (Number(x.cijena) || 0), 0)
  const promijeniStavku = (i, polje, v) => setStavke((arr) => arr.map((s, j) => (j === i ? { ...s, [polje]: v } : s)))
  const dodajStavku = () => setStavke((arr) => [...arr, { naziv: '', cijena: 0 }])
  const makniStavku = (i) => setStavke((arr) => arr.filter((_, j) => j !== i))

  const vozilo = vozila.find((v) => v.gb.toLowerCase() === gb.trim().toLowerCase())
  const gbNijeNadjen = gb.trim() && !vozilo

  const primiGlas = ({ vozilo: v, vozacId: zid, opis: o, napomene: nap }) => {
    if (v) setGb(v.gb)
    if (zid) setVozacId(zid)
    if (o) setOpis(o)
    setNapomene(nap || [])
    setGlasOtvoren(false)
  }

  const procijeni = async () => {
    if (!opis.trim()) return
    setAiRadi(true); setAiPoruka(''); naGresku('')
    try {
      const r = await api.procijeniStetu(opis.trim(), vozilo?.id || null)
      setProcjena(String(Math.round(r.procjena || 0)))
      setStavke(r.stavke || [])
      setObrazlozenje(r.obrazlozenje || '')
    } catch (e) {
      // Ako AI nije konfiguriran (503) ili padne — dopusti ručni unos.
      setAiPoruka(e.message + t('steta.rucno'))
    } finally { setAiRadi(false) }
  }

  const spremi = async () => {
    if (!opis.trim()) { naGresku(t('steta.opisiSto')); return }
    if (gbNijeNadjen) { naGresku(t('steta.gbNePostoji')); return }
    setRadi(true); naGresku('')
    const tijelo = {
      opis: opis.trim(),
      vozilo_id: vozilo?.id || null,
      vozac_id: vozacId ? Number(vozacId) : null,
      procjena: Number(procjena) || 0,
      obrazlozenje: obrazlozenje || null,
      stavke: stavke
        .map((s) => ({ naziv: (s.naziv || '').trim(), cijena: Number(s.cijena) || 0 }))
        .filter((s) => s.naziv),
    }
    try {
      if (uredi) await api.azurirajStetu(pocetna.id, tijelo)
      else await api.kreirajStetu(tijelo)
      naSpremljeno()
    } catch (e) { naGresku(e.message); setRadi(false) }
  }

  return (
    <div className="karta">
      <button type="button" className="btn" style={{ marginTop: 0 }} onClick={() => setGlasOtvoren(true)}>
        {t('steta.izgovori')}
      </button>
      {napomene.length > 0 && (
        <div className="greska" style={{ background: '#fff8e1', color: '#8d6e00' }}>
          {napomene.map((n, i) => <div key={i}>⚠️ {n}</div>)}
        </div>
      )}
      {glasOtvoren && (
        <GlasovnaSteta
          vozila={vozila}
          vozaci={vozaci}
          onPopuni={primiGlas}
          onZatvori={() => setGlasOtvoren(false)}
        />
      )}

      <label>{t('steta.kamion')}</label>
      <input
        list="steta-gb"
        value={gb}
        onChange={(e) => setGb(e.target.value)}
        placeholder={t('steta.phGb')}
        autoCapitalize="characters"
      />
      <datalist id="steta-gb">
        {vozila.map((v) => (
          <option key={v.id} value={v.gb}>{[v.marka, v.registracija].filter(Boolean).join(' · ')}</option>
        ))}
      </datalist>
      {gbNijeNadjen && <p className="meta" style={{ color: 'var(--crvena)' }}>{t('steta.gbNema')}</p>}

      <label>{t('steta.vozac')}</label>
      <select value={vozacId} onChange={(e) => setVozacId(e.target.value)}>
        <option value="">{t('steta.bezVozaca')}</option>
        {vozaci.map((v) => <option key={v.id} value={v.id}>{v.ime}</option>)}
      </select>

      <label>{t('steta.sto')}</label>
      <div className="polje-mik">
        <textarea
          value={opis}
          onChange={(e) => setOpis(e.target.value)}
          placeholder={t('steta.phOpis')}
        />
        <MikrofonGumb naslov={t('steta.diktiraj')} onTekst={(tekst) => setOpis((v) => (v ? v + ' ' : '') + tekst)} />
      </div>

      <button type="button" className="btn sekund" onClick={procijeni} disabled={aiRadi || !opis.trim()}>
        {aiRadi ? t('steta.procjenjujem') : t('steta.procijeni')}
      </button>
      {aiPoruka && <p className="meta" style={{ color: 'var(--narancasta)', marginTop: 6 }}>{aiPoruka}</p>}

      {/* Stavke (uredive) */}
      {stavke.length > 0 && (
        <div style={{ marginTop: 12 }}>
          {stavke.map((st, i) => (
            <div key={i} className="steta-red-uredi">
              <input
                value={st.naziv}
                onChange={(e) => promijeniStavku(i, 'naziv', e.target.value)}
                placeholder={t('steta.nazivStavke')}
              />
              <input
                type="number" inputMode="numeric" step="10" min="0"
                value={st.cijena}
                onChange={(e) => promijeniStavku(i, 'cijena', e.target.value)}
                placeholder={t('steta.cijenaStavke')}
              />
              <span className="steta-x" onClick={() => makniStavku(i)}>×</span>
            </div>
          ))}
        </div>
      )}
      <button type="button" className="btn sekund mali" style={{ marginTop: 8 }} onClick={dodajStavku}>
        {t('steta.dodajStavku')}
      </button>
      {obrazlozenje && <p className="meta" style={{ marginTop: 8, fontStyle: 'italic' }}>🤖 {obrazlozenje}</p>}

      <label>{t('steta.trosak')}</label>
      <input
        type="number"
        inputMode="numeric"
        step="10"
        min="0"
        value={procjena}
        onChange={(e) => setProcjena(e.target.value)}
        placeholder="0"
      />
      {stavke.length > 0 && (
        <span className="steta-zbroj" onClick={() => setProcjena(String(Math.round(zbrojStavki)))}>
          {t('steta.postaviUkupno')}: {eur(zbrojStavki)}
        </span>
      )}

      <div className="btn-red">
        <button className="btn mali" onClick={spremi} disabled={radi || !opis.trim()}>
          {radi ? t('common.spremam') : (uredi ? t('steta.spremiIzmjene') : t('steta.spremiStetu'))}
        </button>
        <button className="btn sekund mali" onClick={naOdustani}>{t('common.odustani')}</button>
      </div>
    </div>
  )
}
