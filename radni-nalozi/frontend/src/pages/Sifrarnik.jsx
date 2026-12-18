import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Bedz, MikrofonGumb, Spinner } from '../ui'
import { useT } from '../i18n'
import { useAuth } from '../auth'
import { MODULI, MODULI_ULOGA } from '../moduli'
import { kljucImena, lijepBroj, useBrojeviIzImenika } from '../imenik'
import { MobFilteri, MobVise, useMobitel } from '../mobilno'

// mala slova + bez kvačica — za pretragu neosjetljivu na dijakritike
function _norm(s) {
  return (s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '')
}

// korisničko ime iz imena: „Ivan Horvat" → „ivan.horvat" (bez kvačica/razmaka)
function _slug(ime) {
  return _norm(ime).split(/\s+/).map((r) => r.replace(/[^a-z0-9]/g, '')).filter(Boolean).join('.')
}

// uloge koje voditelj može dodijeliti u šifrarniku
const ULOGE = ['voditelj', 'poslovodja', 'radnik', 'skladistar', 'vozac']

export default function Sifrarnik({ pocetniTab = 'vozila' }) {
  const { t } = useT()
  const { korisnik } = useAuth()
  const [tab, setTab] = useState(pocetniTab)
  const vlasnik = !!korisnik?.ai_poslovodja   // Integracije (ključevi) vidi samo vlasnik
  // DEMO (prodaja, 09.12.2026.): bez ploča za naše interne sustave (GPS uređaji, ERP veza).
  const interni = vlasnik && import.meta.env.MODE !== 'demo'
  return (
    <Layout naslov={t('sif.title')}>
      <div className="chips">
        <span className={`chip ${tab === 'vozila' ? 'akt' : ''}`} onClick={() => setTab('vozila')}>{t('sif.vozila')}</span>
        <span className={`chip ${tab === 'korisnici' ? 'akt' : ''}`} onClick={() => setTab('korisnici')}>{t('sif.korisnici')}</span>
        {interni && <span className={`chip ${tab === 'gps' ? 'akt' : ''}`} onClick={() => setTab('gps')}>{t('Sifrarnik.tabGps')}</span>}
        {interni && <span className={`chip ${tab === 'integracije' ? 'akt' : ''}`} onClick={() => setTab('integracije')}>{t('Sifrarnik.tabIntegracije')}</span>}
        {vlasnik && <span className={`chip ${tab === 'cartec' ? 'akt' : ''}`} onClick={() => setTab('cartec')}>{t('Sifrarnik.tabCartec')}</span>}
      </div>
      {tab === 'korisnici' && <Korisnici />}
      {tab === 'vozila' && <Vozila />}
      {tab === 'gps' && interni && <GpsUredaji />}
      {tab === 'integracije' && interni && <Integracije />}
      {tab === 'cartec' && vlasnik && <CartecUredjaji />}
    </Layout>
  )
}

// --- Cartec valjci (vlasnik): računalo u radioni se samo prijavi, ovdje ga se odobri ---
// Nitko ne prepisuje ključ: skripta dobije token pri prijavi, vlasnik je samo pusti.
function CartecUredjaji() {
  const { t } = useT()
  const [lista, setLista] = useState(null)
  const [greska, setGreska] = useState('')
  const ucitaj = () => api.cartecUredjaji().then(setLista).catch((e) => setGreska(e.message || t('Sifrarnik.greska')))
  useEffect(() => { ucitaj() }, [])
  const postavi = async (u, odobren) => {
    try { await api.cartecOdobri(u.id, odobren); ucitaj() } catch (e) { setGreska(e.message) }
  }
  const obrisi = async (u) => {
    if (!confirm(t('Sifrarnik.cartecUkloni', { naziv: u.naziv }))) return
    try { await api.cartecObrisi(u.id); ucitaj() } catch (e) { setGreska(e.message) }
  }
  const kad = (iso) => { try { return new Date(iso).toLocaleString('hr-HR') } catch { return '' } }
  if (!lista) return greska ? <div className="card" style={{ color: 'var(--crveno)' }}>{greska}</div> : <Spinner />
  return (
    <div className="card" style={{ maxWidth: 560 }}>
      <h3 style={{ marginTop: 0 }}>{t('Sifrarnik.cartecNaslov')}</h3>
      <p style={{ color: 'var(--muted)', fontSize: 13, marginTop: 0 }}>
        {t('Sifrarnik.cartecOpisA')} <b>{t('Sifrarnik.cartecOdobri')}</b>. {t('Sifrarnik.cartecOpisB')}
      </p>
      {greska && <p style={{ color: 'var(--crveno)' }}>{greska}</p>}
      {!lista.length && <p style={{ color: 'var(--muted)' }}>{t('Sifrarnik.cartecNijedno')}</p>}
      {lista.map((u) => (
        <div key={u.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '8px 0', borderBottom: '1px solid var(--rub, #e5e7eb)' }}>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontWeight: 700 }}>{u.naziv}</div>
            <div style={{ fontSize: 12, color: 'var(--muted)' }}>
              {u.odobren ? t('Sifrarnik.cartecOdobren') : t('Sifrarnik.cartecCeka')} · {t('Sifrarnik.cartecJavioSe', { kad: u.zadnji_kontakt ? kad(u.zadnji_kontakt) : t('Sifrarnik.cartecNikad') })}
              {u.verzija ? ` · ${t('Sifrarnik.cartecSkripta', { v: u.verzija })}` : ''}
              {u.stanje_vrijeme ? ` · ${t('Sifrarnik.cartecStanje', { kad: kad(u.stanje_vrijeme) })}` : ''}
            </div>
            {u.stanje && (
              <details style={{ marginTop: 4 }}>
                <summary style={{ fontSize: 12, cursor: 'pointer' }}>{t('Sifrarnik.cartecDnevnik')}</summary>
                <pre style={{ fontSize: 11, whiteSpace: 'pre-wrap', maxHeight: 260, overflow: 'auto', background: 'var(--pozadina, #f6f7f9)', padding: 6, margin: '4px 0 0' }}>{u.stanje}</pre>
              </details>
            )}
          </div>
          {u.odobren
            ? <button className="btn ghost" style={{ width: 'auto', margin: 0 }} onClick={() => postavi(u, false)}>{t('Sifrarnik.cartecIskljuci')}</button>
            : <button className="btn" style={{ width: 'auto', margin: 0 }} onClick={() => postavi(u, true)}>{t('Sifrarnik.cartecOdobri')}</button>}
          <button className="btn ghost" style={{ width: 'auto', margin: 0, color: 'var(--crveno)' }} onClick={() => obrisi(u)}>✕</button>
        </div>
      ))}
    </div>
  )
}

// --- GPS uređaji (vlasnik): koji Mobilisis GPS uređaj pripada kojem GB-u ---
// Lokacija se veže SAMO po GB-u. Veza se pamti po uređaju, pa je preregistracija
// ne mijenja. Novi uređaj (bez GB-a) se ovdje poveže jednom.
function GpsUredaji() {
  const { t } = useT()
  const [lista, setLista] = useState(null)
  const [greska, setGreska] = useState('')
  const [unos, setUnos] = useState({})
  const [trazi, setTrazi] = useState('')
  const [busy, setBusy] = useState('')

  const ucitaj = () => {
    setGreska('')
    api.gpsUredaji().then((d) => setLista(d.uredaji || [])).catch((e) => setGreska(e.message || t('Sifrarnik.greska')))
  }
  useEffect(ucitaj, [])

  const spremi = async (u, gb) => {
    setBusy(u.id)
    try {
      await api.gpsPoveziUredaj({ id: u.id, gb: (gb || '').trim(), naziv: u.naziv })
      setUnos((x) => ({ ...x, [u.id]: undefined }))
      ucitaj()
    } catch (e) {
      setGreska(e.message || t('Sifrarnik.greska'))
    } finally {
      setBusy('')
    }
  }

  if (greska && !lista) return <div className="card" style={{ color: 'var(--crveno, #c62828)' }}>{greska}</div>
  if (!lista) return <Spinner />
  const q = _norm(trazi)
  const vidljivi = lista.filter((u) => !q || _norm(u.naziv).includes(q) || String(u.gb || '').includes(q))
  const bez = vidljivi.filter((u) => !u.gb)
  const s = vidljivi.filter((u) => u.gb)

  const red = (u) => {
    const v = unos[u.id] ?? (u.gb || '')
    return (
      <div key={u.id} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '7px 0', borderBottom: '1px solid var(--rub, #e5e7eb)' }}>
        <div style={{ flex: 1, minWidth: 0 }}>
          <div style={{ fontWeight: 700 }}>{u.naziv || t('Sifrarnik.gpsUredaj', { id: u.id })}</div>
          <div style={{ fontSize: 12, color: 'var(--muted, #6b7280)' }}>
            {t('Sifrarnik.gpsUredaj', { id: u.id })}{u.izvor ? ` · ${u.izvor === 'rucno' ? t('Sifrarnik.gpsRucno') : t('Sifrarnik.gpsAuto')}` : ''}
          </div>
        </div>
        <span style={{ flex: 'none', fontSize: 13, fontWeight: 700 }}>GB</span>
        <input
          value={v}
          inputMode="numeric"
          placeholder="—"
          onChange={(e) => setUnos((x) => ({ ...x, [u.id]: e.target.value.replace(/\D/g, '') }))}
          onKeyDown={(e) => { if (e.key === 'Enter') spremi(u, v) }}
          style={{ flex: 'none', width: 80, minWidth: 0, padding: '6px 8px', fontSize: 15, margin: 0 }}
        />
        <button className="btn" disabled={busy === u.id || String(v) === String(u.gb || '')} onClick={() => spremi(u, v)}
          style={{ flex: 'none', width: 'auto', minWidth: 0, margin: 0, padding: '7px 14px', fontSize: 14 }}>
          {busy === u.id ? '…' : t('common.spremi')}
        </button>
      </div>
    )
  }

  return (
    <div>
      <p style={{ fontSize: 13, color: 'var(--muted, #6b7280)', margin: '4px 0 10px' }}>
        {t('Sifrarnik.gpsOpis')}
      </p>
      {greska && <div style={{ color: 'var(--crveno, #c62828)', marginBottom: 8 }}>{greska}</div>}
      <input placeholder={t('Sifrarnik.gpsTrazi')} value={trazi} onChange={(e) => setTrazi(e.target.value)}
        style={{ width: '100%', maxWidth: 360, padding: '7px 10px', marginBottom: 10 }} />
      <div className="card" style={{ marginBottom: 12, padding: 12, border: "1px solid var(--rub, #e5e7eb)", borderRadius: 12 }}>
        <div style={{ fontWeight: 800, color: bez.length ? 'var(--crveno, #c62828)' : undefined, marginBottom: 4 }}>
          {t('Sifrarnik.gpsBezGb', { n: bez.length })}
        </div>
        {bez.length ? bez.map(red) : <div style={{ color: 'var(--muted, #6b7280)' }}>{t('Sifrarnik.gpsSviImaju')}</div>}
      </div>
      <div className="card" style={{ padding: 12, border: "1px solid var(--rub, #e5e7eb)", borderRadius: 12 }}>
        <div style={{ fontWeight: 800, marginBottom: 4 }}>{t('Sifrarnik.gpsPovezani', { n: s.length })}</div>
        {s.map(red)}
      </div>
    </div>
  )
}

// --- Integracije (vlasnik): APROSS / Zagreb Data — ključ se lijepi ovdje, bez terminala ---
function Integracije() {
  const { t } = useT()
  const [st, setSt] = useState(null)
  const [kljuc, setKljuc] = useState('')
  const [korisnik, setKorisnik] = useState('')
  const [lozinka, setLozinka] = useState('')
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [radi, setRadi] = useState(false)
  const [cjen, setCjen] = useState(null)        // status cjenika nabavnih cijena
  const [cjenRadi, setCjenRadi] = useState(false)
  const datRef = useRef(null)

  const [adresa, setAdresa] = useState('')
  const ucitaj = () => api.arossStanje().then((s) => { setSt(s); setKorisnik(s?.korisnik || ''); setAdresa(s?.adresa || '') }).catch((e) => setGreska(e.message))
  const ucitajCjenik = () => api.cjenikStanje().then(setCjen).catch(() => {})
  useEffect(() => { ucitaj(); ucitajCjenik() }, [])

  const uveziCjenik = async (e) => {
    const file = e.target.files?.[0]
    if (datRef.current) datRef.current.value = ''   // dopusti ponovni odabir iste datoteke
    if (!file) return
    setGreska(''); setPoruka(''); setCjenRadi(true)
    try {
      const r = await api.cjenikUvoz(file)
      setPoruka(t('Sifrarnik.intCjenikUvezen', { n: r.uneseno, u: r.ukupno_u_cjeniku }))
      ucitajCjenik()
    } catch (err) { setGreska(err.message) } finally { setCjenRadi(false) }
  }
  const datum = (iso) => { try { return new Date(iso).toLocaleDateString('hr-HR') } catch { return '' } }

  const spremi = async () => {
    setGreska(''); setPoruka(''); setRadi(true)
    try {
      const telo = {}
      if (kljuc.trim()) telo.api_key = kljuc.trim()
      telo.user = korisnik.trim()           // korisnik se uvijek šalje (može biti i prazan)
      if (lozinka) telo.lozinka = lozinka
      if (adresa.trim() !== (st?.adresa || '')) telo.adresa = adresa.trim()
      const novo = await api.arossSpremi(telo)
      setSt(novo); setKljuc(''); setLozinka(''); setAdresa(novo?.adresa || '')
      setPoruka(t('Sifrarnik.intSpremljeno'))
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  const testiraj = async () => {
    setGreska(''); setPoruka(''); setRadi(true)
    try {
      const r = await api.arossTest()
      setPoruka(r.poruka || (r.ok ? t('Sifrarnik.intSpojRadi') : t('Sifrarnik.intSpojNeRadi')))
    } catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  const obrisi = async () => {
    if (!confirm(t('Sifrarnik.intObrisiPitanje'))) return
    setGreska(''); setPoruka(''); setRadi(true)
    try { setSt(await api.arossSpremi({ api_key: '' })); setPoruka(t('Sifrarnik.intKljucObrisan')) }
    catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  return (
    <div className="card" style={{ maxWidth: 560 }}>
      <h3 style={{ marginTop: 0 }}>{t('Sifrarnik.intNaslov')}</h3>
      {greska && <p style={{ color: 'var(--crveno)' }}>{greska}</p>}
      {poruka && <p style={{ color: 'var(--zelena, green)' }}>{poruka}</p>}

      <p style={{ color: 'var(--muted)', fontSize: 13, marginTop: 0 }}>
        {t('Sifrarnik.intStatus')}{' '}
        {st?.povezano
          ? <b style={{ color: 'var(--zelena, green)' }}>{t('Sifrarnik.intPovezano', { kraj: st.kljuc_kraj })}</b>
          : <b style={{ color: 'var(--crveno)' }}>{t('Sifrarnik.intNijePovezano')}</b>}
        {st && st.ima_basic ? ` · ${t('Sifrarnik.intBasic')}` : ''}
      </p>
      {st && (
        <p style={{ margin: '0 0 10px', padding: '6px 10px', borderRadius: 8, fontWeight: 700, fontSize: 13,
          background: st.testna ? 'var(--s-ceka-bg, #fdf1dd)' : 'rgba(22,163,74,.1)',
          color: st.testna ? 'var(--s-ceka, #b45309)' : 'var(--zelena, green)' }}>
          {st.testna ? t('Sifrarnik.intTestna') : t('Sifrarnik.intPrava')}
        </p>
      )}

      <label style={{ display: 'block', fontSize: 13, marginBottom: 4 }}>
        {t('Sifrarnik.intAdresaLbl')}
      </label>
      <input
        type="text"
        value={adresa}
        onChange={(e) => setAdresa(e.target.value)}
        placeholder="https://bravel-api-test.zgdata.hr/api5"
        autoComplete="off"
        style={{ width: '100%', padding: 8, boxSizing: 'border-box', marginBottom: 8 }}
      />
      <label style={{ display: 'block', fontSize: 13, marginBottom: 4 }}>
        {t('Sifrarnik.intKljucLbl')}
      </label>
      <input
        type="password"
        value={kljuc}
        onChange={(e) => setKljuc(e.target.value)}
        placeholder={st?.ima_kljuc ? t('Sifrarnik.intKljucSpremljen') : 'API-KEY…'}
        autoComplete="off"
        style={{ width: '100%', padding: 8, boxSizing: 'border-box', marginBottom: 8 }}
      />
      <label style={{ display: 'block', fontSize: 13, marginBottom: 4 }}>
        {t('Sifrarnik.intBasicLbl')}
      </label>
      <input
        type="text"
        value={korisnik}
        onChange={(e) => setKorisnik(e.target.value)}
        placeholder={t('Sifrarnik.intKorisnikPh')}
        autoComplete="off"
        style={{ width: '100%', padding: 8, boxSizing: 'border-box', marginBottom: 8 }}
      />
      <input
        type="password"
        value={lozinka}
        onChange={(e) => setLozinka(e.target.value)}
        placeholder={st?.ima_basic ? t('Sifrarnik.intLozinkaSpremljena') : t('Sifrarnik.intLozinkaPh')}
        autoComplete="off"
        style={{ width: '100%', padding: 8, boxSizing: 'border-box', marginBottom: 8 }}
      />
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        <button className="btn" disabled={radi || (!kljuc.trim() && !korisnik.trim() && !lozinka && adresa.trim() === (st?.adresa || ''))} onClick={spremi}>💾 {t('common.spremi')}</button>
        <button className="btn ghost" disabled={radi || !st?.ima_kljuc} onClick={testiraj}>{t('Sifrarnik.intTestiraj')}</button>
        {st?.ima_kljuc && <button className="btn ghost" disabled={radi} onClick={obrisi} style={{ color: 'var(--crveno)' }}>{t('common.obrisi')}</button>}
      </div>
      <p style={{ color: 'var(--muted)', fontSize: 12, marginBottom: 0 }}>
        {t('Sifrarnik.intNapomena')}
      </p>

      <hr style={{ margin: '18px 0', border: 0, borderTop: '1px solid var(--line, #eee)' }} />
      <h3 style={{ marginTop: 0 }}>{t('Sifrarnik.intCijene')}</h3>
      <p style={{ color: 'var(--muted)', fontSize: 13, marginTop: 0 }}>
        {t('Sifrarnik.intCijeneA')} <b>{t('Sifrarnik.intKocka')}</b> {t('Sifrarnik.intCijeneB')}
      </p>
      <p style={{ color: 'var(--muted)', fontSize: 13, marginTop: 0 }}>
        {t('Sifrarnik.intStatus')}{' '}
        {cjen?.artikala
          ? <b style={{ color: 'var(--zelena, green)' }}>{t('Sifrarnik.intArtikala', { n: cjen.artikala })}{cjen.azurirano ? ` · ${datum(cjen.azurirano)}` : ''}</b>
          : <b style={{ color: 'var(--crveno)' }}>{t('Sifrarnik.intCjenikNije')}</b>}
      </p>
      <input ref={datRef} type="file" accept=".xls,.xlsx,.xlsm" onChange={uveziCjenik}
        disabled={cjenRadi} style={{ display: 'none' }} />
      <button className="btn" disabled={cjenRadi} onClick={() => datRef.current?.click()}>
        {cjenRadi ? t('sif.uvozim') : t('Sifrarnik.intUveziKocka')}
      </button>
    </div>
  )
}

function Korisnici() {
  const mob = useMobitel()
  const { t } = useT()
  const [lista, setLista] = useState(null)
  const [greska, setGreska] = useState('')
  const [otvori, setOtvori] = useState(false)
  const [f, setF] = useState({ ime: '', telefon: '' })
  const [noviRezultat, setNoviRezultat] = useState(null)  // prikaz generiranih pristupnih podataka
  const [samoPortal, setSamoPortal] = useState(false)     // filter: samo korisnici portala
  const izImenika = useBrojeviIzImenika()                 // službeni broj iz Flota OS imenika (siguran spoj po imenu)

  // uvoz radnika
  const [uvozOtvori, setUvozOtvori] = useState(false)
  const [uvozTekst, setUvozTekst] = useState('')
  const [uvozRezultat, setUvozRezultat] = useState(null)
  const [uvozRadi, setUvozRadi] = useState(false)

  // 🔑 Lozinke portala — vidi ih SAMO vlasnik (šifrirana kopija na serveru)
  const { korisnik: ja } = useAuth()
  const vlasnik = !!ja?.ai_poslovodja
  const [prikaziLozinke, setPrikaziLozinke] = useState(false)
  const [lozinke, setLozinke] = useState({})
  const ucitajLozinke = () => { if (vlasnik) api.lozinkeKorisnika().then(setLozinke).catch((e) => setGreska(e.message)) }

  // ✉️ Gmail adrese za prijavu preko Googlea (18.12.2026.) — čita i upisuje ih samo voditelj;
  // dok prijava preko Googlea nije uključena (ili nisi voditelj) polja nema.
  const [google, setGoogle] = useState(null)
  const ucitajGoogle = () => { if (ja?.uloga === 'voditelj') api.googleAdrese().then(setGoogle).catch(() => setGoogle(null)) }

  const ucitaj = () => { api.korisnici().then(setLista).catch((e) => setGreska(e.message)); if (prikaziLozinke) ucitajLozinke(); ucitajGoogle() }
  useEffect(() => { ucitaj() }, [])
  useEffect(() => { if (prikaziLozinke) ucitajLozinke() }, [prikaziLozinke])

  const uvezi = async () => {
    setGreska(''); setUvozRezultat(null); setUvozRadi(true)
    try {
      const r = await api.uvozKorisnika(uvozTekst, 'radnik')
      setUvozRezultat(r); setUvozTekst(''); ucitaj()
    } catch (e) { setGreska(e.message) } finally { setUvozRadi(false) }
  }

  const spremi = async (e) => {
    e.preventDefault()
    setGreska('')
    try {
      // Uvijek serviser (radnik koji se prijavljuje). Bez korisničkog imena i
      // lozinke — server generira; prikažemo za predaju.
      const nk = await api.kreirajKorisnika({ ime: f.ime, telefon: f.telefon, uloga: 'radnik', prijavljuje_se: true })
      setNoviRezultat({ ime: nk.ime, korisnicko_ime: nk.korisnicko_ime, lozinka: nk.pocetna_lozinka })
      setF({ ime: '', telefon: '' })
      ucitaj()
    } catch (err) { setGreska(err.message) }
  }

  const prebaciAktivan = async (k) => {
    await api.azurirajKorisnika(k.id, { aktivan: !k.aktivan }); ucitaj()
  }
  const prebaciPrijavu = async (k) => {
    await api.azurirajKorisnika(k.id, { prijavljuje_se: k.prijavljuje_se === false }); ucitaj()
  }
  const prebaciNarucitelja = async (k) => {
    try { await api.azurirajKorisnika(k.id, { narucitelj: !k.narucitelj }); ucitaj() }
    catch (e) { setGreska(e.message) }
  }
  // Ne-mehaničar (npr. skladištar) kojeg se smije dodijeliti na nalog kao mehaničara.
  const prebaciRadiNaNalozima = async (k) => {
    try { await api.azurirajKorisnika(k.id, { radi_na_nalozima: !k.radi_na_nalozima }); ucitaj() }
    catch (e) { setGreska(e.message) }
  }
  const prebaciUlogu = async (k, nova) => {
    if (!nova || nova === k.uloga) return
    try { await api.azurirajKorisnika(k.id, { uloga: nova }); ucitaj() }
    catch (e) { setGreska(e.message) }
  }
  const urediFunkciju = async (k) => {
    const nova = window.prompt(t('sif.funkcijaUpit'), k.funkcija || '')
    if (nova === null) return
    try { await api.azurirajKorisnika(k.id, { funkcija: nova.trim() }); ucitaj() }
    catch (e) { setGreska(e.message) }
  }

  if (lista === null) return <Spinner />
  return (
    <>
      {greska && <div className="greska">{greska}</div>}

      {/* Uvoz radnika iz popisa imena */}
      {!uvozOtvori ? (
        !mob && <button className="btn sekund" onClick={() => setUvozOtvori(true)}>{t('sif.uvoziRadnike')}</button>
      ) : (
        <div className="karta">
          <label style={{ marginTop: 0 }}>{t('sif.zalijepiImena')}</label>
          <p className="meta" style={{ marginTop: 0 }}>{t('sif.uvozRadHint')}</p>
          <textarea
            value={uvozTekst}
            onChange={(e) => setUvozTekst(e.target.value)}
            placeholder={'Kobeščak Davor\nAzinović Mario\nKarthik Raju'}
            style={{ minHeight: 140 }}
          />
          {uvozRezultat && (
            <>
              <div className="uspjeh">{t('sif.uvozRadRezultat', { d: uvozRezultat.dodano, p: uvozRezultat.preskoceno })}</div>
              {uvozRezultat.korisnici.length > 0 && (
                <div className="dio-lista" style={{ marginTop: 8 }}>
                  {uvozRezultat.korisnici.map((u) => (
                    <div key={u.korisnicko_ime} className="steta-stavka">
                      <span>{u.ime}</span>
                      <span className="c">@{u.korisnicko_ime} · <b style={{ fontFamily: 'monospace' }}>{u.lozinka}</b></span>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
          <div className="btn-red">
            <button className="btn mali" onClick={uvezi} disabled={uvozRadi || !uvozTekst.trim()}>{uvozRadi ? t('sif.uvozim') : t('sif.uveziBtn')}</button>
            <button className="btn sekund mali" onClick={() => { setUvozOtvori(false); setUvozRezultat(null) }}>{t('sif.zatvori')}</button>
          </div>
        </div>
      )}

      {noviRezultat && (
        <div className="karta dr-ok">
          <div><b>✅ {t('radnik.dodan')}:</b> {noviRezultat.ime}</div>
          <div className="meta">{t('radnik.korisnicko')}: <b>{noviRezultat.korisnicko_ime}</b> · {t('radnik.lozinka')}: <b style={{ fontFamily: 'monospace', fontSize: 15 }}>{noviRezultat.lozinka}</b></div>
          <p className="meta" style={{ margin: '4px 0 0' }}>{t('sif.predaj')}</p>
          <div className="btn-red" style={{ marginTop: 6 }}>
            <button className="btn mali" onClick={() => { setNoviRezultat(null); setOtvori(true) }}>➕ {t('radnik.josJedan')}</button>
            <button className="btn sekund mali" onClick={() => setNoviRezultat(null)}>{t('common.zatvori')}</button>
          </div>
        </div>
      )}
      {!otvori && !noviRezultat && (mob ? (
        <div className="btn-red" style={{ marginTop: 0 }}>
          <button className="btn" onClick={() => setOtvori(true)}>➕ {t('sif.noviKorisnik')}</button>
          {!uvozOtvori && <MobVise><button className="btn sekund" onClick={() => setUvozOtvori(true)}>{t('sif.uvoziRadnike')}</button></MobVise>}
        </div>
      ) : <button className="btn" onClick={() => setOtvori(true)} style={{ marginTop: 12 }}>➕ {t('sif.noviKorisnik')}</button>)}
      {otvori && (
        <form className="karta" onSubmit={spremi}>
          <label>{t('sif.ime')}</label>
          <input value={f.ime} onChange={(e) => setF({ ...f, ime: e.target.value })} required autoFocus />
          <label>{t('sif.telefonOpc')}</label>
          <input value={f.telefon} onChange={(e) => setF({ ...f, telefon: e.target.value })} />
          <p className="meta" style={{ marginTop: 6 }}>{t('sif.autoHint')}</p>
          <div className="btn-red">
            <button className="btn mali">{t('sif.noviKorisnik')}</button>
            <button type="button" className="btn sekund mali" onClick={() => setOtvori(false)}>{t('common.odustani')}</button>
          </div>
        </form>
      )}
      <MobFilteri aktivno={samoPortal || prikaziLozinke}
        sazetak={[samoPortal && t('sif.samoPortal'), prikaziLozinke && t('Sifrarnik.prikaziLozinke')].filter(Boolean).join(' · ')}>
      <label className="portal-filter">
        <input type="checkbox" checked={samoPortal} onChange={(e) => setSamoPortal(e.target.checked)} />
        {t('sif.samoPortal')}
      </label>
      {vlasnik && (
        <label className="portal-filter">
          <input type="checkbox" checked={prikaziLozinke} onChange={(e) => setPrikaziLozinke(e.target.checked)} />
          {t('Sifrarnik.prikaziLozinke')}
        </label>
      )}
      </MobFilteri>
      {lista.filter((k) => !samoPortal || ['voditelj', 'poslovodja', 'skladistar'].includes(k.uloga)).map((k) => (
        <KorisnikKartica key={k.id} k={k} ULOGE={ULOGE}
          prebaciAktivan={prebaciAktivan} prebaciUlogu={prebaciUlogu} prebaciPrijavu={prebaciPrijavu}
          prebaciNarucitelja={prebaciNarucitelja} prebaciRadiNaNalozima={prebaciRadiNaNalozima} urediFunkciju={urediFunkciju} setGreska={setGreska}
          imenik={izImenika[kljucImena(k.ime)]}
          lozinka={vlasnik && prikaziLozinke ? (lozinke[String(k.id)] ?? null) : undefined}
          naLozinkuPostavljenu={ucitajLozinke}
          gmail={google?.ukljuceno ? (google.adrese?.[String(k.id)] || '') : undefined} naGmail={ucitajGoogle} />
      ))}
    </>
  )
}

function KorisnikKartica({ k, ULOGE, prebaciAktivan, prebaciUlogu, prebaciPrijavu, prebaciNarucitelja, prebaciRadiNaNalozima, urediFunkciju, setGreska, imenik, lozinka, naLozinkuPostavljenu, gmail, naGmail }) {
  const { t } = useT()
  const [otvoren, setOtvoren] = useState(false)
  return (
    <div className={'karta kk' + (k.aktivan ? '' : ' kk-neaktivan')}>
      <button type="button" className="kk-glava" onClick={() => setOtvoren((o) => !o)}>
        <span className="kk-ime" style={{ opacity: k.aktivan ? 1 : 0.5 }}>{k.ime}</span>
        <span className="kk-un">@{k.korisnicko_ime}</span>
        <span className="kk-spacer" />
        <Bedz vrsta="srednji" tekst={t('uloga.' + k.uloga)} />
        <span className="kk-chev">{otvoren ? '▴' : '▾'}</span>
      </button>
      {k.funkcija && <p className="meta kk-funk">{k.funkcija}</p>}
      {imenik && (
        <p className="meta kk-funk" title={t('Sifrarnik.imenikTitle')}>
          ☎️ <a href={'tel:' + imenik.broj}>{lijepBroj(imenik.broj)}</a>{imenik.kratki ? ` · ${imenik.kratki}` : ''}
        </p>
      )}
      {lozinka !== undefined && (
        <p className="meta kk-funk" style={{ userSelect: 'all' }}>
          {lozinka ? <>{t('Sifrarnik.lozinka')} <b style={{ fontFamily: 'monospace', fontSize: 14 }}>{lozinka}</b></> : t('Sifrarnik.lozinkaNepoznata')}
        </p>
      )}
      {otvoren && (
        <div className="kk-tijelo">
          <p className="meta" style={{ display: 'flex', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            {t('sif.uloga')}:
            <select value={k.uloga} onChange={(e) => prebaciUlogu(k, e.target.value)} style={{ width: 'auto', margin: 0 }}>
              {ULOGE.map((o) => <option key={o} value={o}>{t('uloga.' + o)}</option>)}
            </select>
          </p>
          {k.uloga === 'radnik' && (
            <p className="meta">{t('sif.vrsta')}: <strong>{k.prijavljuje_se === false ? t('sif.nePrijavljuje') : t('sif.serviser')}</strong></p>
          )}
          <div className="btn-red">
            <button className="btn sekund mali" onClick={() => prebaciAktivan(k)}>
              {k.aktivan ? t('sif.deaktiviraj') : t('sif.aktiviraj')}
            </button>
            {k.uloga === 'radnik' && (
              <button className="btn sekund mali" onClick={() => prebaciPrijavu(k)}>
                {k.prijavljuje_se === false ? t('sif.postaviServiser') : t('sif.postaviNePrijavljuje')}
              </button>
            )}
            {k.uloga !== 'radnik' && (
              <button className={'btn mali ' + (k.radi_na_nalozima ? '' : 'sekund')} onClick={() => prebaciRadiNaNalozima(k)}
                title={t('Sifrarnik.radiNaNalozimaTitle')}>
                {k.radi_na_nalozima ? t('Sifrarnik.radiNaNalozimaDa') : t('Sifrarnik.radiNaNalozima')}
              </button>
            )}
            <button className={'btn mali ' + (k.narucitelj ? '' : 'sekund')} onClick={() => prebaciNarucitelja(k)}>
              {k.narucitelj ? t('sif.jeNarucitelj') : t('sif.nijeNarucitelj')}
            </button>
            <button className="btn sekund mali" onClick={() => urediFunkciju(k)}>
              {k.funkcija ? t('sif.urediFunkciju') : t('sif.dodajFunkciju')}
            </button>
          </div>
          <ModuliEditor k={k} naGresku={setGreska} />
          <ResetLozinke korisnikId={k.id} naGresku={setGreska} naPostavljeno={naLozinkuPostavljenu} />
          {gmail !== undefined && <GmailAdresa korisnikId={k.id} adresa={gmail} naGresku={setGreska} naSpremljeno={naGmail} />}
        </div>
      )}
    </div>
  )
}

function ModuliEditor({ k, naGresku }) {
  const { t } = useT()
  const [otvori, setOtvori] = useState(false)
  // Početno vidljivi: ako je postavljena allow-lista → ona; inače zadano po ulozi.
  const pocetno = () => Array.isArray(k.moduli)
    ? new Set(k.moduli)
    : new Set((MODULI_ULOGA[k.uloga] || []))
  const [vidljivi, setVidljivi] = useState(pocetno)
  const [radi, setRadi] = useState(false)
  const [ok, setOk] = useState(false)
  const toggle = (key) => setVidljivi((s) => {
    const n = new Set(s); if (n.has(key)) n.delete(key); else n.add(key); return n
  })
  const spremi = async () => {
    setRadi(true); setOk(false)
    try {
      const lista = MODULI.filter((m) => vidljivi.has(m.key)).map((m) => m.key)
      await api.azurirajKorisnika(k.id, { moduli: lista })
      k.moduli = lista
      setOk(true); setTimeout(() => setOk(false), 1500)
    } catch (e) { naGresku(e.message) } finally { setRadi(false) }
  }
  return (
    <div className="moduli-ed">
      <button className="btn sekund mali" onClick={() => setOtvori((o) => !o)}>{t('mod.uredi')}</button>
      {otvori && (
        <div className="moduli-panel">
          <p className="meta">{t('mod.pomoc')}</p>
          {MODULI.filter((m) => m.key !== '/plan' || k.uloga === 'voditelj' || k.uloga === 'poslovodja').map((m) => (
            <label key={m.key} className="moduli-row">
              <input type="checkbox" checked={vidljivi.has(m.key)} onChange={() => toggle(m.key)} />
              <span>{m.ikona} {m.literal ? m.txt : t(m.txt)}</span>
            </label>
          ))}
          <button className="btn mali" onClick={spremi} disabled={radi}>{ok ? t('mod.spremljeno') : t('mod.spremi')}</button>
        </div>
      )}
    </div>
  )
}

// ✉️ Gmail adresa s kojom korisnik ulazi gumbom „Prijavi se s Googleom” (stara prijava ostaje).
function GmailAdresa({ korisnikId, adresa, naGresku, naSpremljeno }) {
  const { t } = useT()
  const [otvori, setOtvori] = useState(false)
  const [nova, setNova] = useState(adresa || '')
  const [radi, setRadi] = useState(false)
  const [poruka, setPoruka] = useState('')
  const spremi = async (vrijednost) => {
    setRadi(true); naGresku('')
    try {
      await api.azurirajKorisnika(korisnikId, { google_email: vrijednost })
      setPoruka(t(vrijednost ? 'Sifrarnik.gmailSpremljeno' : 'Sifrarnik.gmailMaknuto'))
      setOtvori(false)
      naSpremljeno?.()
    } catch (e) { naGresku(e.message) } finally { setRadi(false) }
  }
  if (!otvori) {
    return (
      <div className="kk-gmail" style={{ marginTop: 8 }}>
        {adresa && <p className="meta" style={{ margin: '0 0 6px', overflowWrap: 'anywhere' }}>{t('Sifrarnik.gmail')} <b>{adresa}</b></p>}
        {poruka && <p className="meta" style={{ color: 'var(--zelena)', margin: '0 0 6px' }}>{poruka}</p>}
        <button className="btn sekund mali" onClick={() => { setNova(adresa || ''); setPoruka(''); setOtvori(true) }}>
          {t(adresa ? 'Sifrarnik.gmailPromijeni' : 'Sifrarnik.gmailDodaj')}
        </button>
      </div>
    )
  }
  return (
    <div className="kk-gmail" style={{ marginTop: 8 }}>
      <input type="email" inputMode="email" autoCapitalize="none" autoComplete="off" placeholder="ime.prezime@gmail.com"
        value={nova} onChange={(e) => setNova(e.target.value)} aria-label={t('Sifrarnik.gmail')} autoFocus />
      <p className="meta" style={{ margin: '4px 0 0' }}>{t('Sifrarnik.gmailHint')}</p>
      <div className="btn-red">
        <button className="btn mali" onClick={() => spremi(nova.trim())} disabled={radi || !nova.trim()}>{t('common.spremi')}</button>
        {adresa && <button className="btn sekund mali" onClick={() => spremi('')} disabled={radi}>{t('Sifrarnik.gmailMakni')}</button>}
        <button className="btn sekund mali" onClick={() => setOtvori(false)}>{t('common.odustani')}</button>
      </div>
    </div>
  )
}

function ResetLozinke({ korisnikId, naGresku, naPostavljeno }) {
  const { t } = useT()
  const [otvori, setOtvori] = useState(false)
  const [nova, setNova] = useState('')
  const [uspjeh, setUspjeh] = useState(false)
  const [radi, setRadi] = useState(false)

  if (uspjeh) return <p className="meta" style={{ color: 'var(--zelena)', marginTop: 8 }}>{t('sif.resetiran')}</p>
  if (!otvori) {
    return (
      <button className="btn sekund mali" style={{ marginTop: 8 }} onClick={() => setOtvori(true)}>
        {t('sif.resetLoz')}
      </button>
    )
  }
  const spremi = async () => {
    if (nova.length < 8) { naGresku(t('sif.lozKratka')); return }
    setRadi(true)
    try {
      // Reset lozinke ujedno AKTIVIRA račun — inače prijava i dalje ne radi.
      await api.azurirajKorisnika(korisnikId, { lozinka: nova, aktivan: true })
      setUspjeh(true)
      naPostavljeno?.()
    } catch (e) { naGresku(e.message) } finally { setRadi(false) }
  }
  return (
    <div style={{ marginTop: 8 }}>
      <input type="text" placeholder={t('sif.novaLoz')} value={nova} onChange={(e) => setNova(e.target.value)} />
      <div className="btn-red">
        <button className="btn mali" onClick={spremi} disabled={radi || !nova}>{t('sif.postavi')}</button>
        <button className="btn sekund mali" onClick={() => setOtvori(false)}>{t('common.odustani')}</button>
      </div>
    </div>
  )
}

function Vozila() {
  const { t } = useT()
  const nav = useNavigate()
  const [lista, setLista] = useState(null)
  const [greska, setGreska] = useState('')
  const [otvori, setOtvori] = useState(false)
  const [uvozOtvori, setUvozOtvori] = useState(false)
  const [uvozTekst, setUvozTekst] = useState('')
  const [uvozRezultat, setUvozRezultat] = useState(null)
  const [uvozRadi, setUvozRadi] = useState(false)
  const [f, setF] = useState({ gb: '', registracija: '', marka: '', model: '' })

  // Tražilica vozila po garažnom broju (i registraciji/marki)
  const [q, setQ] = useState('')

  const ucitaj = () => api.vozila().then(setLista).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])

  const spremi = async (e) => {
    e.preventDefault()
    setGreska('')
    try {
      await api.kreirajVozilo(f)
      setF({ gb: '', registracija: '', marka: '', model: '' })
      setOtvori(false); ucitaj()
    } catch (err) { setGreska(err.message) }
  }

  const uvezi = async () => {
    setGreska(''); setUvozRezultat(null); setUvozRadi(true)
    try {
      const r = await api.uvozVozila(uvozTekst)
      setUvozRezultat(r); setUvozTekst(''); ucitaj()
    } catch (err) { setGreska(err.message) } finally { setUvozRadi(false) }
  }

  if (lista === null) return <Spinner />

  const nq = _norm(q.trim())
  const trazi = nq.length > 0
  const prikazana = trazi
    ? lista.filter((v) => _norm(`${v.gb} ${v.registracija || ''} ${v.marka || ''} ${v.model || ''}`).includes(nq))
    : lista

  return (
    <>
      {greska && <div className="greska">{greska}</div>}

      {/* Tražilica vozila po garažnom broju */}
      <div className="polje-mik" style={{ marginBottom: 12 }}>
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('sif.traziVozilo')} />
        <MikrofonGumb naslov={t('sif.traziVozilo')} onTekst={(tekst) => setQ(tekst)} />
      </div>

      {trazi && <p className="meta" style={{ marginTop: 12 }}>{prikazana.length} {t('sif.rezultata')}</p>}
      {prikazana.length === 0 ? (
        <p className="meta" style={{ marginTop: 12 }}>{t('sif.nemaRezultata', { q: q.trim() })}</p>
      ) : prikazana.map((v) => (
        <div key={v.id} className="karta klik" onClick={() => nav(`/vozila/${v.id}`)}>
          <div className="naslov-red">
            <div>
              <h3 style={{ margin: 0 }}>{v.gb}</h3>
              <p className="meta" style={{ margin: '4px 0 0' }}>{[v.marka, v.model, v.registracija].filter(Boolean).join(' · ') || '—'}</p>
            </div>
            <span className="meta" style={{ fontSize: 13 }}>{t('sif.povijest')}</span>
          </div>
        </div>
      ))}
    </>
  )
}
