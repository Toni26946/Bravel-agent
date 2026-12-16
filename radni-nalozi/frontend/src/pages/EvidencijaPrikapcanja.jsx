import { useEffect, useState } from 'react'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner, useAutoOsvjezi } from '../ui'
import { useT } from '../i18n'
import { useAuth } from '../auth'
import ProvjeriZaduzenja from '../ProvjeriZaduzenja'
import PitajBroj from '../PitajBroj'

// Vozača kamiona mijenja svatko tko radi prikapčanje (Toni 08.12.2026.: „uglavnom bude Karthick”).
const SMIJE_VOZACA = ['voditelj', 'poslovodja', 'skladistar']

// Evidencija prikapčanja — vlastita stranica.
//  1) „Trenutno" — tko vozi koju prikolicu (zadnji događaj = prikačeno)
//  2) Dnevnik svih događaja (prikačeno/otkačeno) s filterima i ispisom
export default function EvidencijaPrikapcanja() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const [trenutno, setTrenutno] = useState(null)
  const [rows, setRows] = useState(null)
  const [vrsta, setVrsta] = useState('')
  const [q, setQ] = useState('')
  const [parkinzi, setParkinzi] = useState([])
  // Otvoren je NAJVIŠE JEDAN uređivač (vozač ✎ ili 🅿️) na cijelom popisu: { gb: prikolica, tip }
  const [uredi, setUredi] = useState(null)

  const ucitajTrenutno = () => api.prikapcanjeTrenutno().then(setTrenutno).catch(() => setTrenutno([]))
  const ucitajDnevnik = (v = vrsta) => api.dnevnikPrikapcanja({ vrsta: v, dana: 180 }).then(setRows).catch(() => setRows([]))
  useEffect(() => { ucitajTrenutno(); ucitajDnevnik(''); api.parkinzi().then(setParkinzi).catch(() => {}) }, [])
  useAutoOsvjezi(() => { ucitajTrenutno(); ucitajDnevnik(vrsta) }, 60000)

  const oznaka = (x) => (x.vrsta === 'prikaceno' ? `🔗 ${t('spremne.prikaceno')}` : `⛓️‍💥 ${t('spremne.otkaceno')}`)
  const kada = (iso) => { try { return new Date(iso).toLocaleString('hr-HR') } catch (_) { return iso } }
  const datumKratko = (iso) => { try { return new Date(iso).toLocaleDateString('hr-HR') } catch (_) { return iso } }

  return (
    <Layout naslov={t('tab.prikapcanje')}>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('prikapcanje.opis')}</p>

      {/* 🔎 Provjeri zaduženja — tko smije mijenjati vozača kamiona (Karthick, Toni 16.12.2026.) */}
      {SMIJE_VOZACA.includes(korisnik?.uloga) && <ProvjeriZaduzenja onPromjena={ucitajTrenutno} />}
      {/* 📱 Vozač bez WhatsAppa na službenom broju — pitaj ga i upiši broj (Toni 16.12.2026.) */}
      {SMIJE_VOZACA.includes(korisnik?.uloga) && <PitajBroj />}

      <NovaPromjena trenutno={trenutno} parkinzi={parkinzi} onGotovo={() => { ucitajTrenutno(); ucitajDnevnik(vrsta) }} />

      {/* Trenutno — tko vozi koju prikolicu */}
      {(() => {
        const upit = q.trim().toLowerCase()
        const filtrirano = (trenutno || []).filter((x) => {
          if (!upit) return true
          return [x.kamion_gb, x.kamion_reg, x.prikolica_gb, x.reg, x.vozac]
            .some((v) => (v || '').toString().toLowerCase().includes(upit))
        })
        return (
          <>
            <div className="sekcija-naslov" style={{ marginTop: 0 }}>
              🚚 {t('prikapcanje.trenutno')} {trenutno ? `(${filtrirano.length}${upit ? '/' + trenutno.length : ''})` : ''}
            </div>
            <input
              className="pretraga-input"
              style={{ marginBottom: 8 }}
              placeholder={t('prikapcanje.trazi')}
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            <div className="karta">
              {trenutno === null ? <Spinner /> : trenutno.length === 0 ? (
                <p className="meta" style={{ margin: 0 }}>{t('prikapcanje.nemaTrenutno')}</p>
              ) : filtrirano.length === 0 ? (
                <p className="meta" style={{ margin: 0 }}>{t('prikapcanje.nemaRezultata')}</p>
              ) : (
                <table className="di-tab pk-trenutno">
                  <thead>
                    <tr><th>{t('spremne.kamion')}</th><th>{t('spremne.prikolica')}</th>
                      <th>{t('spremne.vozac')}</th><th>{t('spremne.od')}</th><th className="no-print"></th></tr>
                  </thead>
                  <tbody>
                    {filtrirano.map((x) => (
                      <RedakTrenutno key={x.prikolica_gb} x={x} parkinzi={parkinzi} datumKratko={datumKratko}
                        otvoreno={uredi && uredi.gb === x.prikolica_gb ? uredi.tip : null}
                        onOtvori={(tip) => setUredi((u) => (u && u.gb === x.prikolica_gb && u.tip === tip) || !tip ? null : { gb: x.prikolica_gb, tip })}
                        onGotovo={() => { setUredi(null); ucitajTrenutno(); ucitajDnevnik(vrsta) }} />
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          </>
        )
      })()}

      {/* Dnevnik svih događaja */}
      <div className="sekcija-naslov">📋 {t('prikapcanje.dnevnik')}</div>
      <div className="karta">
        <div className="vz-filteri no-print">
          {['', 'prikaceno', 'otkaceno'].map((v) => (
            <button key={v || 'sve'} className={'vz-fil' + (vrsta === v ? ' akt' : '')}
              onClick={() => { setVrsta(v); ucitajDnevnik(v) }}>
              {v === '' ? t('vozila.sve') : v === 'prikaceno' ? t('spremne.prikaceno') : t('spremne.otkaceno')}
            </button>
          ))}
          <button className="btn sekund mali" onClick={() => window.print()}>🖨️ {t('spremne.ispisi')}</button>
        </div>
        {rows === null ? <Spinner /> : rows.length === 0 ? (
          <p className="meta">{t('spremne.nemaEvidencije')}</p>
        ) : (() => {
          const upit = q.trim().toLowerCase()
          const dnevnikFiltriran = rows.filter((x) => {
            if (!upit) return true
            return [x.kamion_gb, x.prikolica_gb, x.vozac, x.lokacija]
              .some((v) => (v || '').toString().toLowerCase().includes(upit))
          })
          if (dnevnikFiltriran.length === 0) {
            return <p className="meta">{t('prikapcanje.nemaRezultata')}</p>
          }
          return (
            <div className="dnevnik-ispis">
              <h3 className="di-naslov">{t('spremne.evidencija')}</h3>
              <div className="tab-klizi">
              <table className="di-tab">
                <thead>
                  <tr><th>{t('spremne.kada')}</th><th>{t('spremne.dogadaj')}</th><th>{t('spremne.kamion')}</th>
                    <th>{t('spremne.prikolica')}</th><th>{t('spremne.vozac')}</th><th>{t('spremne.lokacijaKol')}</th></tr>
                </thead>
                <tbody>
                  {dnevnikFiltriran.map((x) => (
                    <tr key={x.id}>
                      <td>{kada(x.vrijeme)}</td>
                      <td>{oznaka(x)}</td>
                      <td>{x.kamion_gb || '—'}</td>
                      <td>{x.prikolica_gb}</td>
                      <td>{x.vozac || '—'}</td>
                      <td>{x.lokacija || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              </div>
            </div>
          )
        })()}
      </div>
    </Layout>
  )
}

// Ručni unos promjene prikapčanja: odaberi prikolicu + (novi) kamion → Prikači/Otkači.
// Vozila se biraju iz padajućih popisa (matični popis), da se ne tipka GB.
function NovaPromjena({ trenutno, parkinzi, onGotovo }) {
  const { t } = useT()
  const [otvoren, setOtvoren] = useState(false)
  const [vozila, setVozila] = useState(null)
  const [prikolicaGb, setPrikolicaGb] = useState('')
  const [kamionGb, setKamionGb] = useState('')
  const [vozac, setVozac] = useState('')
  const [lokacija, setLokacija] = useState('')
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')

  useEffect(() => {
    if (otvoren && vozila === null) api.vozilaRegistar().then(setVozila).catch(() => setVozila([]))
  }, [otvoren, vozila])

  const jePrikolica = (v) => /prikolic/i.test(v.kategorija || '') || /prikolic|šlep|slep/i.test(v.tip || '')
  const jeKamion = (v) => /kamion/i.test(v.kategorija || '')
  const sortGb = (a, b) => {
    const na = parseInt(a.gb, 10), nb = parseInt(b.gb, 10)
    if (!isNaN(na) && !isNaN(nb)) return na - nb
    return (a.gb || '').localeCompare(b.gb || '')
  }
  const prikolice = (vozila || []).filter(jePrikolica).sort(sortGb)
  const kamioni = (vozila || []).filter(jeKamion).sort(sortGb)

  const posalji = async (vrsta) => {
    if (!prikolicaGb) { setGreska(t('prikapcanje.trebaPrikolica')); return }
    if (vrsta === 'prikaceno' && !kamionGb) { setGreska(t('prikapcanje.trebaKamion')); return }
    // Ako odabrani kamion već vuče drugu prikolicu — traži potvrdu (auto-otkači).
    if (vrsta === 'prikaceno') {
      const stara = (trenutno || []).find((x) => x.kamion_gb === kamionGb && x.prikolica_gb !== prikolicaGb)
      if (stara && !window.confirm(t('prikapcanje.potvrdiZamjenu', { kamion: kamionGb, stara: stara.prikolica_gb, nova: prikolicaGb }))) {
        return
      }
    }
    setRadi(true); setGreska('')
    try {
      await api.zabiljeziPrikapcanje({
        prikolica_gb: prikolicaGb,
        vrsta,
        kamion_gb: vrsta === 'prikaceno' ? kamionGb : null,
        vozac: vozac.trim() || null,
        // Parking se pamti samo kad se prikolica otkači (ostavi negdje).
        lokacija: vrsta === 'otkaceno' ? (lokacija || null) : null,
      })
      setPrikolicaGb(''); setKamionGb(''); setVozac(''); setLokacija(''); setOtvoren(false)
      onGotovo()
    } catch (e) { setGreska(e.message || t('pv2.greska')) } finally { setRadi(false) }
  }

  return (
    <div className="karta" style={{ marginBottom: 12 }}>
      <div className="fs-glava" onClick={() => setOtvoren((o) => !o)}>
        <strong>➕ {t('prikapcanje.novaPromjena')}</strong>
        <span className="meta">{otvoren ? '▲' : '▼'}</span>
      </div>
      {otvoren && (
        <div style={{ marginTop: 10 }}>
          {vozila === null ? <Spinner /> : (
            <>
              <label style={{ marginTop: 0 }}>{t('spremne.kamion')}</label>
              <select className="pretraga-input" value={kamionGb} onChange={(e) => setKamionGb(e.target.value)}>
                <option value="">{t('prikapcanje.odaberiKamion')}</option>
                {kamioni.map((v) => (
                  <option key={v.gb} value={v.gb}>{v.gb}{v.registracija ? ` · ${v.registracija}` : ''}</option>
                ))}
              </select>
              <label style={{ marginTop: 8 }}>{t('prikapcanje.prikljucno')}</label>
              <select className="pretraga-input" value={prikolicaGb} onChange={(e) => setPrikolicaGb(e.target.value)}>
                <option value="">{t('prikapcanje.odaberiPrikolicu')}</option>
                {prikolice.map((v) => (
                  <option key={v.gb} value={v.gb}>{v.gb}{v.registracija ? ` · ${v.registracija}` : ''}</option>
                ))}
              </select>
              <label style={{ marginTop: 8 }}>{t('spremne.vozac')}</label>
              <input className="pretraga-input" placeholder={t('spremne.vozacOpc')}
                value={vozac} onChange={(e) => setVozac(e.target.value)} />
              <label style={{ marginTop: 8 }}>🅿️ {t('prikapcanje.parkingOtkaci')}</label>
              <select className="pretraga-input" value={lokacija} onChange={(e) => setLokacija(e.target.value)}>
                <option value="">{t('spremne.odaberiParking')}</option>
                {(parkinzi || []).map((p) => <option key={p.id} value={p.naziv}>{p.naziv}</option>)}
              </select>
              {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
              <div className="btn-red" style={{ marginTop: 10 }}>
                <button className="btn" disabled={radi} onClick={() => posalji('prikaceno')}>🔗 {t('spremne.prikaceno')}</button>
                <button className="btn sekund" disabled={radi} onClick={() => posalji('otkaceno')}>⛓️‍💥 {t('spremne.otkaceno')}</button>
              </div>
              <p className="meta" style={{ marginTop: 6 }}>{t('prikapcanje.napomenaUnos')}</p>
            </>
          )}
        </div>
      )}
    </div>
  )
}

// Redak „Trenutno": uz svaku prikačenu prikolicu gumb 🅿️ — otkači je i upiši na kojem
// je parkingu ostavljena (npr. popravljena prikolica koja se vozi na parking).
// „Radni nalozi · Karthick Raju (prikapčanje)” → „Karthick Raju”; Flotin autor ostaje kakav jest.
export function tkoKratko(autor) {
  return String(autor || '').replace(/^Radni nalozi\s*·\s*/, '').replace(/\s*\((prikapčanje|prikapcanje)\)\s*$/, '').trim()
}

// Flota piše lokalno vrijeme bez zone („2026-12-08T14:20:05”) → „08.12. 14:20”.
export function kadaKratko(ts) {
  const m = /^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(String(ts || ''))
  return m ? `${m[3]}.${m[2]}. ${m[4]}:${m[5]}` : ''
}

function RedakTrenutno({ x, parkinzi, datumKratko, otvoreno, onOtvori, onGotovo }) {
  const { t } = useT()
  const { korisnik } = useAuth()
  // Vozača kamiona mijenja svatko tko radi prikapčanje (Toni 08.12.2026.: „uglavnom bude Karthick”).
  const smijeVozaca = SMIJE_VOZACA.includes(korisnik?.uloga)
  const vozacOtvoren = otvoreno === 'vozac'
  const otvoren = otvoreno === 'parking'
  const setOtvoren = (v) => onOtvori(v ? 'parking' : null)
  const [lok, setLok] = useState('')
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')

  const spremi = async () => {
    if (!lok) { setGreska(t('prikapcanje.trebaParking')); return }
    setRadi(true); setGreska('')
    try {
      await api.zabiljeziPrikapcanje({
        prikolica_gb: x.prikolica_gb, vrsta: 'otkaceno',
        kamion_gb: x.kamion_gb || null, lokacija: lok,
      })
      setLok('')
      onGotovo()
    } catch (e) { setGreska(e.message || t('pv2.greska')) } finally { setRadi(false) }
  }

  return (
    <>
      <tr className={'pk-red' + (vozacOtvoren || otvoren ? ' pk-otvoren' : '')}>
        <td className="pk-kamion"><strong>🚚 {x.kamion_gb || '—'}</strong>{x.kamion_reg ? <span className="meta"> · {x.kamion_reg}</span> : ''}</td>
        <td className="pk-prikolica">🛻 {x.prikolica_gb}{x.reg ? <span className="meta"> · {x.reg}</span> : ''}</td>
        <td className="pk-vozac">
          {x.vozac || '—'}
          {smijeVozaca && x.kamion_gb && (
            <button className="btn sekund mali no-print" style={{ marginLeft: 6 }} title={t('vozacKam.uredi')}
              aria-label={t('vozacKam.uredi')} onClick={() => onOtvori('vozac')}>✎</button>
          )}
          {x.vozac_promijenio && (
            <div className="meta" style={{ fontSize: '0.8em' }}>
              {t('vozacKam.promijenio', { tko: tkoKratko(x.vozac_promijenio), kada: kadaKratko(x.vozac_promijenjeno) })}
            </div>
          )}
        </td>
        <td className="pk-od" data-label={t('spremne.od')}>{x.vrijeme ? datumKratko(x.vrijeme) : '—'}</td>
        <td className="no-print pk-akcija">
          <button className="btn sekund mali" onClick={() => onOtvori('parking')}>🅿️ {t('prikapcanje.naParking')}</button>
        </td>
      </tr>
      {vozacOtvoren && (
        <VozacKamiona x={x} onZatvori={() => onOtvori(null)} onGotovo={onGotovo} />
      )}
      {otvoren && (
        <tr className="no-print pk-uredi">
          <td colSpan={5}>
            <div className="meta" style={{ marginBottom: 6 }}>
              {t('prikapcanje.naParkingOpis', { prikolica: x.prikolica_gb, kamion: x.kamion_gb || '—' })}
            </div>
            {(parkinzi || []).length === 0 ? <div className="meta">{t('spremne.trebaParking')}</div> : (
              <select className="pretraga-input" value={lok} onChange={(e) => setLok(e.target.value)} autoFocus>
                <option value="">{t('spremne.odaberiParking')}</option>
                {parkinzi.map((p) => <option key={p.id} value={p.naziv}>{p.naziv}</option>)}
              </select>
            )}
            {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
            <div className="btn-red" style={{ marginTop: 8 }}>
              <button className="btn" disabled={radi || !lok} onClick={spremi}>⛓️‍💥 {t('prikapcanje.otkaciNaParking')}</button>
              <button className="btn sekund" disabled={radi} onClick={() => setOtvoren(false)}>{t('prikapcanje.odustani')}</button>
            </div>
          </td>
        </tr>
      )}
    </>
  )
}

// Popis vozača za izbornik dijele svi retci (jedan zahtjev, svjež 60 s).
let _vozaciKes = null
function ucitajVozace() {
  if (!_vozaciKes || Date.now() - _vozaciKes.t > 60000) {
    const p = api.vozaciIzbor().then((r) => r.vozaci || [])
    p.catch(() => { _vozaciKes = null })
    _vozaciKes = { t: Date.now(), p }
  }
  return _vozaciKes.p
}

const _kljuc = (s) => (s || '').toString().toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/\s+/g, ' ').trim()

// Vozač kamiona — padajući izbornik s tražilicom, obrazac ISPOD retka (08.12.2026.).
// Sprema se u Flota OS (zaduženja s poviješću); RN popis ga odmah čita natrag.
function VozacKamiona({ x, onZatvori, onGotovo }) {
  const { t } = useT()
  const [vozaci, setVozaci] = useState(null)
  // Polje za NOVOG vozača je prazno (Toni 08.12.2026.) — trenutni stoji samo kao „Sada: …” iznad.
  const [ime, setIme] = useState('')
  const [sukob, setSukob] = useState(null)
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)
  const [pokusaj, setPokusaj] = useState(0)

  // Popis se ne smije zaglaviti na „Učitavam…”: nakon 20 s ili greške → poruka + „Pokušaj ponovno”.
  useEffect(() => {
    let ziv = true
    setVozaci(null); setGreska('')
    const rok = setTimeout(() => {
      if (!ziv) return
      _vozaciKes = null
      setVozaci([]); setGreska(t('vozacKam.nemaPopisa'))
    }, 20000)
    ucitajVozace()
      .then((v) => { if (ziv) { clearTimeout(rok); setVozaci(v) } })
      .catch((e) => { if (ziv) { clearTimeout(rok); setVozaci([]); setGreska(e.message || t('vozacKam.nemaPopisa')) } })
    return () => { ziv = false; clearTimeout(rok) }
  }, [pokusaj])

  const kamioniOpis = (v) => (v.kamioni || []).map((k) => `🚚 ${k.kamion_gb}`).join(', ')
  const q = _kljuc(ime)
  const tocan = (vozaci || []).find((v) => _kljuc(v.ime) === q)
  const ponuda = (vozaci || []).filter((v) => !q || _kljuc(v.ime).includes(q)).slice(0, 8)

  const posalji = async (b) => {
    setRadi(true); setGreska('')
    try {
      await api.urediVozacaKamiona({ kamion_gb: x.kamion_gb, ...b })
      _vozaciKes = null
      onGotovo()
    } catch (e) {
      if (e.status === 409 && e.detalj && Array.isArray(e.detalj.sukobi)) {
        setSukob(e.detalj.sukobi)
      } else setGreska(e.message || t('pv2.greska'))
    } finally { setRadi(false) }
  }
  // Jedan vozač po kamionu (Toni 08.12.2026.: „Ništa privremeno.”) — novi zamjenjuje starog.
  // Uz sukob: `premjesti` ga skida s drugog kamiona, inače vozi oba (npr. dizaličar).
  const spremi = (potvrdi = false, premjesti = true) => {
    if (!tocan) { setGreska(t('vozacKam.nepoznat')); return }
    posalji({ vrsta: 'stalno', vozac: tocan.ime, potvrdi, premjesti })
  }

  return (
    <tr className="no-print pk-uredi">
      <td colSpan={5}>
        <div className="meta" style={{ marginBottom: 2 }}>{t('vozacKam.opis', { kamion: x.kamion_gb })}</div>
        <div className="meta" style={{ marginBottom: 6 }}>
          {x.vozac ? t('vozacKam.sada', { vozac: x.vozac }) : t('vozacKam.sadaNema')}
        </div>
        {vozaci === null ? <div className="meta">{t('vozacKam.ucitavam')}</div> : (vozaci.length === 0 && greska) ? (
          <button type="button" className="btn sekund mali" onClick={() => setPokusaj((n) => n + 1)}>↻ {t('vozacKam.ponovno')}</button>
        ) : (
          <>
            <input className="pretraga-input" value={ime} autoFocus placeholder={t('vozacKam.trazi')}
              aria-label={t('vozacKam.trazi')}
              style={{ width: '100%', maxWidth: 420, boxSizing: 'border-box', border: '2px solid var(--akcent, #2563eb)',
                borderRadius: 8, padding: '10px 12px', fontSize: 16, background: 'var(--povrsina, #fff)' }}
              onChange={(e) => { setIme(e.target.value); setSukob(null); setGreska('') }} />
            {!tocan && (
              <div style={{ display: 'flex', flexDirection: 'column', gap: 4, marginTop: 6 }}>
                {ponuda.length === 0 ? <div className="meta">{t('vozacKam.nemaPogodaka')}</div> : ponuda.map((v) => (
                  <button key={v.ime} type="button" className="btn sekund mali" style={{ textAlign: 'left' }}
                    onClick={() => { setIme(v.ime); setSukob(null); setGreska('') }}>
                    {v.ime}
                    <span className="meta"> · {(v.kamioni || []).length ? kamioniOpis(v) : t('vozacKam.slobodan')}
                      {v.u_evidenciji === false ? ` · ${t('vozacKam.nijeUEvidenciji')}` : ''}</span>
                  </button>
                ))}
              </div>
            )}
            {tocan && (tocan.kamioni || []).length > 0 && (
              <div className="meta" style={{ marginTop: 4 }}>{kamioniOpis(tocan)}</div>
            )}
          </>
        )}
        {sukob && sukob.length > 0 && (
          <div className="greska" style={{ marginTop: 6 }}>
            {t('vozacKam.sukob', {
              vozac: sukob[0].vozac,
              kamioni: sukob.map((s) => s.kamion_gb).join(', '),
            })}
          </div>
        )}
        {greska && <div className="greska" style={{ marginTop: 6 }}>{greska}</div>}
        <div className="btn-red" style={{ marginTop: 8, flexWrap: 'wrap' }}>
          {sukob ? (<>
            <button className="btn" disabled={radi} onClick={() => spremi(true, true)}>{t('vozacKam.premjesti', { kamion: x.kamion_gb })}</button>
            <button className="btn sekund" disabled={radi} onClick={() => spremi(true, false)}>{t('vozacKam.voziOba')}</button>
          </>) : (
            <button className="btn" disabled={radi || !tocan}
              style={tocan && !radi ? { opacity: 1, fontWeight: 700, boxShadow: '0 0 0 2px var(--akcent, #2563eb)' } : { opacity: 0.45 }}
              onClick={() => spremi(false)}>
              {tocan ? `✔ ${t('vozacKam.spremiIme', { vozac: tocan.ime })}` : t('vozacKam.spremi')}
            </button>
          )}
          <button className="btn sekund" disabled={radi} onClick={() => posalji({ vrsta: 'bez', vozac: null })}>{t('vozacKam.bez')}</button>
          <button className="btn sekund" disabled={radi} onClick={onZatvori}>{t('prikapcanje.odustani')}</button>
        </div>
      </td>
    </tr>
  )
}
