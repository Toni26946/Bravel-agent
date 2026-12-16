import { useEffect, useMemo, useState } from 'react'
import { useNavigate, useParams } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { useAuth } from '../auth'
import { Spinner } from '../ui'
import { useT } from '../i18n'
import GbPolje from '../GbPolje'

// Novi ili postojeći obrazac zaduženja kamiona/prikolice.
// Zaglavlje (registracije, datum, potpisnici) + popis opreme s +/- oznakama.
export default function ZaduzenjeDetalj({ novo = false, vrsta = 'zaduzenje' }) {
  const { t } = useT()
  const nav = useNavigate()
  const { id } = useParams()
  const { korisnik } = useAuth()
  const [z, setZ] = useState(null)
  const [stavke, setStavke] = useState([])
  const [radi, setRadi] = useState(false)
  const [greska, setGreska] = useState('')
  const [poruka, setPoruka] = useState('')
  const [vozaci, setVozaci] = useState([])
  const [rucniVozac, setRucniVozac] = useState(false)  // upis novog vozača (izvan popisa)

  useEffect(() => {
    api.zaduzenjeVozaci().then((v) => setVozaci(v || [])).catch(() => setVozaci([]))
  }, [])
  // Popis vozila (GB → registracija, naziv) za polja Kamion / Prikolica
  const [vozila, setVozila] = useState(null)
  useEffect(() => { api.vozilaRegistar().then((v) => setVozila(v || [])).catch(() => setVozila([])) }, [])

  useEffect(() => {
    let ziv = true
    if (novo) {
      api.zaduzenjePredlozak().then((p) => {
        if (!ziv) return
        const sve = [...(p.kamion || []), ...(p.prikolica || [])]
        setStavke(sve)
        setZ({
          kamion_registracija: '', prikolica_registracija: '', vozac: '',
          datum: new Date().toISOString().slice(0, 10),
          odradio: '', predao: '', preuzeo: '', napomena: '', status: 'u_tijeku', vrsta,
        })
      }).catch(() => setGreska(t('zad.greskaUcitavanje')))
    } else {
      api.zaduzenje(id).then((d) => {
        if (!ziv) return
        setZ(d)
        setStavke(d.stavke || [])
      }).catch(() => setGreska(t('zad.greskaUcitavanje')))
    }
    return () => { ziv = false }
  }, [id, novo, vrsta])

  const postavi = (polje, vrijednost) => setZ((s) => ({ ...s, [polje]: vrijednost }))

  const postaviStavku = (idx, izmjene) => {
    setStavke((lista) => lista.map((s, i) => (i === idx ? { ...s, ...izmjene } : s)))
  }

  const oznaciSve = (grupa, stanje) => {
    setStavke((lista) => {
      // Razduženje povezano sa zaduženjem: „Sve vraćeno" označi samo ono što je bilo predano.
      const pov = z && z.vrsta === 'razduzenje' && z.zaduzenje_id && lista.some((s) => s.predano_stanje === 'da')
      return lista.map((s) => {
        if (s.grupa !== grupa) return s
        if (pov && stanje === 'da' && s.predano_stanje !== 'da') return s
        return { ...s, stanje, kolicina: stanje === 'da' ? (s.predano_kolicina ?? s.kom) : s.kolicina }
      })
    })
  }

  const spremi = async (noviStatus) => {
    // Obavezno: kamion, prikolica i vozač.
    const fali = []
    if (!(z.kamion_registracija || '').trim()) fali.push(t('zad.kamion'))
    if (!(z.prikolica_registracija || '').trim()) fali.push(t('zad.prikolica'))
    if (!(z.vozac || '').trim()) fali.push(t('zad.vozac'))
    if (fali.length) { setGreska(t('zad.faliPolja', { polja: fali.join(', ') })); setPoruka(''); return }
    setRadi(true); setGreska(''); setPoruka('')
    const telo = {
      kamion_registracija: z.kamion_registracija,
      kamion_gb: z.kamion_gb,
      prikolica_registracija: z.prikolica_registracija,
      prikolica_gb: z.prikolica_gb,
      vozac: z.vozac,
      datum: z.datum,
      odradio: z.odradio,
      predao: z.predao,
      preuzeo: z.preuzeo,
      napomena: z.napomena,
      status: noviStatus || z.status,
      vrsta: z.vrsta || 'zaduzenje',
      stavke,
    }
    try {
      if (novo) {
        const kreiran = await api.kreirajZaduzenje(telo)
        nav(`/zaduzenja/${kreiran.id}`, { replace: true })
      } else {
        const az = await api.azurirajZaduzenje(id, telo)
        setZ(az); setStavke(az.stavke || [])
        setPoruka(t('zad.spremljeno'))
        setTimeout(() => setPoruka(''), 2500)
      }
    } catch (e) { setGreska(e.message || t('pv2.greska')) } finally { setRadi(false) }
  }

  // Razduženje: otvori postojeće ili napravi novo iz ovog zaduženja (isti kamion, prikolica, vozač, oprema).
  const razduzi = async () => {
    if (z.razduzenje_id) { nav(`/zaduzenja/${z.razduzenje_id}`); return }
    if (!window.confirm(t('zad.potvrdiRazduzenje'))) return
    setRadi(true); setGreska('')
    try { const r = await api.razduziZaduzenje(id); nav(`/zaduzenja/${r.id}`) }
    catch (e) { setGreska(e.message || t('pv2.greska')) } finally { setRadi(false) }
  }

  const obrisi = async () => {
    if (!window.confirm(t('zad.potvrdiBrisanje'))) return
    setRadi(true)
    try { await api.obrisiZaduzenje(id); nav('/zaduzenja', { replace: true }) }
    catch (e) { setGreska(e.message || t('pv2.greska')); setRadi(false) }
  }

  const kamionStavke = useMemo(() => stavke.filter((s) => s.grupa === 'kamion'), [stavke])
  const prikolicaStavke = useMemo(() => stavke.filter((s) => s.grupa === 'prikolica'), [stavke])
  const brojPredanih = stavke.filter((s) => s.stanje === 'da').length
  // Razduženje: računaju se stavke koje su bile predane kod zaduženja; ako je samostalno
  // (ili u zaduženju ništa nije označeno) — sve stavke.
  const povezano = !!(z && z.zaduzenje_id) && stavke.some((s) => s.predano_stanje === 'da')
  const relevantna = (s) => (povezano ? s.predano_stanje === 'da' : true)
  const razdRelevantne = stavke.filter(relevantna)
  const fali = razdRelevantne.filter((s) => s.stanje === 'ne')

  if (!z) return <Layout naslov={t('tab.zaduzenja')} nazad="/zaduzenja">{greska ? <p className="greska">{greska}</p> : <Spinner />}</Layout>

  const smijeBrisati = korisnik?.uloga === 'voditelj' && !novo
  const zavrseno = z.status === 'zavrseno'
  const razd = (z.vrsta || 'zaduzenje') === 'razduzenje'
  const naslov = razd ? (novo ? t('zad.novoRazduzenje') : t('zad.razduzenje')) : (novo ? t('zad.novo') : t('zad.naslov'))

  return (
    <Layout naslov={naslov} nazad="/zaduzenja">
      <div className="zad-obrazac">
        {razd && (
          <div className="karta zad-razd-info">
            <p className="meta" style={{ margin: 0 }}>↩️ {t('zad.razdOpis')}</p>
            {z.zaduzenje_id && (
              <button type="button" className="zad-veza no-print" onClick={() => nav(`/zaduzenja/${z.zaduzenje_id}`)}>
                {t('zad.izZaduzenja', { datum: '#' + z.zaduzenje_id })}
              </button>
            )}
          </div>
        )}
        {/* Zaglavlje */}
        <div className="karta no-print-sjena">
          <div className="zad-glava">
            <GbPolje id="zad-kamion" naslov={t('zad.kamionGb')} kategorija="kamion" vozila={vozila}
              gb={z.kamion_gb} registracija={z.kamion_registracija}
              onPromjena={(v) => setZ((s) => ({ ...s, kamion_gb: v.gb, kamion_registracija: v.registracija }))} />
            <GbPolje id="zad-prikolica" naslov={t('zad.prikolicaGb')} kategorija="prikolica" vozila={vozila}
              gb={z.prikolica_gb} registracija={z.prikolica_registracija}
              onPromjena={(v) => setZ((s) => ({ ...s, prikolica_gb: v.gb, prikolica_registracija: v.registracija }))} />
            <div>
              <label>{t('zad.vozac')} <span className="zad-ob">*</span></label>
              {(rucniVozac || vozaci.length === 0) ? (
                <>
                  <input className={'pretraga-input' + (!(z.vozac || '').trim() ? ' zad-prazno-ob' : '')} value={z.vozac || ''}
                    onChange={(e) => postavi('vozac', e.target.value)} placeholder={t('zad.vozacPh')} autoFocus={rucniVozac} />
                  {vozaci.length > 0 && (
                    <button type="button" className="zad-veza" onClick={() => { setRucniVozac(false); postavi('vozac', '') }}>
                      ‹ {t('zad.izPopisa')}
                    </button>
                  )}
                </>
              ) : (
                <select className={'pretraga-input' + (!(z.vozac || '').trim() ? ' zad-prazno-ob' : '')}
                  value={z.vozac || ''}
                  onChange={(e) => { if (e.target.value === '__novi__') { setRucniVozac(true); postavi('vozac', '') } else postavi('vozac', e.target.value) }}>
                  <option value="">{t('zad.odaberiVozaca')}</option>
                  {/* Postojeća vrijednost koja nije u popisu (npr. stari slobodni unos) */}
                  {z.vozac && !vozaci.includes(z.vozac) && <option value={z.vozac}>{z.vozac}</option>}
                  {vozaci.map((v) => (
                    <option key={v} value={v}>{v}</option>
                  ))}
                  <option value="__novi__">➕ {t('zad.noviVozac')}</option>
                </select>
              )}
            </div>
            <div>
              <label>{t('zad.datum')}</label>
              <input type="date" className="pretraga-input" value={z.datum || ''}
                onChange={(e) => postavi('datum', e.target.value)} />
            </div>
          </div>
        </div>

        {/* Popis opreme */}
        <ZadGrupa naslov={'🚚 ' + t('zad.kamion')} stavke={kamionStavke} grupa="kamion" razd={razd} relevantna={relevantna}
          stavkeSve={stavke} postaviStavku={postaviStavku} oznaciSve={oznaciSve} zakljucano={zavrseno} t={t} />
        <ZadGrupa naslov={'🛻 ' + t('zad.prikolica')} stavke={prikolicaStavke} grupa="prikolica" razd={razd} relevantna={relevantna}
          stavkeSve={stavke} postaviStavku={postaviStavku} oznaciSve={oznaciSve} zakljucano={zavrseno} t={t} />

        {/* Potpisnici */}
        <div className="karta">
          <div className="zad-potpisi">
            <div>
              <label>{t('zad.odradio')}</label>
              <input className="pretraga-input" value={z.odradio || ''} onChange={(e) => postavi('odradio', e.target.value)} />
            </div>
            <div>
              <label>{t('zad.predao')}</label>
              <input className="pretraga-input" value={z.predao || ''} onChange={(e) => postavi('predao', e.target.value)} />
            </div>
            <div>
              <label>{t('zad.preuzeo')}</label>
              <input className="pretraga-input" value={z.preuzeo || ''} onChange={(e) => postavi('preuzeo', e.target.value)} />
            </div>
          </div>
          <label style={{ marginTop: 8 }}>{t('zad.napomena')}</label>
          <textarea className="pretraga-input" rows={2} value={z.napomena || ''}
            onChange={(e) => postavi('napomena', e.target.value)} />
        </div>

        {razd ? (
          <>
            <p className="meta">{t('zad.vraceno', { n: razdRelevantne.filter((s) => s.stanje === 'da').length, uk: razdRelevantne.length })}</p>
            {fali.length > 0 && (
              <div className="greska zad-fali">{t('zad.fali', { n: fali.length, sto: fali.map((s) => s.oprema).join(', ') })}</div>
            )}
          </>
        ) : (
          <p className="meta">{t('zad.predano', { n: brojPredanih, uk: stavke.length })}</p>
        )}
        {greska && <div className="greska">{greska}</div>}
        {poruka && <div className="uspjeh">{poruka}</div>}

        <div className="btn-red zad-gumbi no-print" style={{ flexWrap: 'wrap', gap: 8 }}>
          <button className="btn" disabled={radi} onClick={() => spremi()}>💾 {t('zad.spremi')}</button>
          {!novo && !zavrseno && (
            <button className="btn" disabled={radi} onClick={() => spremi('zavrseno')}>✅ {t('zad.zavrsi')}</button>
          )}
          {!novo && zavrseno && (
            <button className="btn sekund" disabled={radi} onClick={() => spremi('u_tijeku')}>↩️ {t('zad.vratiTijek')}</button>
          )}
          {!novo && !razd && (
            <button className="btn" disabled={radi} onClick={razduzi}>
              ↩️ {z.razduzenje_id ? t('zad.otvoriRazduzenje') : t('zad.razduzi')}
            </button>
          )}
          {!novo && <button className="btn sekund" onClick={() => window.print()}>🖨️ {t('zad.ispisi')}</button>}
          {smijeBrisati && <button className="btn opasno" disabled={radi} onClick={obrisi}>🗑️ {t('zad.obrisi')}</button>}
        </div>
      </div>
    </Layout>
  )
}

// Jedna grupa opreme (kamion ili prikolica) — tablica sa +/- oznakama.
function ZadGrupa({ naslov, stavke, grupa, stavkeSve, postaviStavku, oznaciSve, zakljucano, t, razd = false, relevantna = () => true }) {
  // Razduženje: „Predano" = snimka iz zaduženja; „+" = vraćeno. Fali = predano, a nije vraćeno.
  const predanoZnak = (s) => (s.predano_stanje === 'da' ? '✓' : s.predano_stanje === 'ne' ? '✗' : '—')
  const fali = (s) => razd && s.stanje === 'ne' && relevantna(s)
  // Indeks stavke u punom popisu (postaviStavku radi po globalnom indeksu).
  const idxOf = (s) => stavkeSve.indexOf(s)
  return (
    <div className="karta zad-grupa">
      <div className="zad-grupa-glava">
        <strong>{naslov}</strong>
        {!zakljucano && (
          <div className="no-print" style={{ display: 'flex', gap: 6 }}>
            <button className="btn sekund mali" onClick={() => oznaciSve(grupa, 'da')}>{razd ? t('zad.sveVraceno') : t('zad.sviPredani')}</button>
            <button className="btn sekund mali" onClick={() => oznaciSve(grupa, '')}>{t('zad.ocisti')}</button>
          </div>
        )}
      </div>
      <div className="tab-klizi">
      <table className="zad-tab">
        <thead>
          <tr>
            <th className="zad-br">#</th>
            <th>{t('zad.oprema')}</th>
            <th className="zad-kom">{t('zad.kom')}</th>
            {razd && <th className="zad-kom">{t('zad.predanoKol')}</th>}
            <th className="zad-pm">{razd ? t('zad.vracenoKol') + ' +/−' : '+/−'}</th>
            <th className="zad-nap">{t('zad.napomenaKratko')}</th>
          </tr>
        </thead>
        <tbody>
          {stavke.map((s) => {
            const gi = idxOf(s)
            return (
              <tr key={grupa + '-' + s.br}
                className={(razd ? fali(s) : s.stanje === 'ne') ? 'zad-manjka' : (razd && !relevantna(s) ? 'zad-nepredano' : '')}>
                <td className="zad-br">{s.br}</td>
                <td>{s.oprema}{fali(s) && <strong className="zad-fali-oznaka">{t('ZaduzenjeDetalj.faliOznaka')}</strong>}</td>
                <td className="zad-kom">{s.kom}</td>
                {razd && <td className="zad-kom">{predanoZnak(s)}</td>}
                <td className="zad-pm">
                  <div className="zad-toggle">
                    <button
                      type="button"
                      className={'zad-btn zad-plus' + (s.stanje === 'da' ? ' akt' : '')}
                      disabled={zakljucano}
                      onClick={() => postaviStavku(gi, { stanje: s.stanje === 'da' ? '' : 'da', kolicina: s.stanje === 'da' ? s.kolicina : s.kom })}
                      aria-label={t('zad.predana')}
                    >+</button>
                    <button
                      type="button"
                      className={'zad-btn zad-minus' + (s.stanje === 'ne' ? ' akt' : '')}
                      disabled={zakljucano}
                      onClick={() => postaviStavku(gi, { stanje: s.stanje === 'ne' ? '' : 'ne' })}
                      aria-label={t('zad.manjka')}
                    >−</button>
                  </div>
                </td>
                <td className="zad-nap">
                  <input
                    className="zad-nap-inp"
                    value={s.napomena || ''}
                    disabled={zakljucano}
                    onChange={(e) => postaviStavku(gi, { napomena: e.target.value })}
                  />
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      </div>
    </div>
  )
}
