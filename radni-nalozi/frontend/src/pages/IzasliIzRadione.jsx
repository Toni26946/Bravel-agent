import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner, useAutoOsvjezi } from '../ui'
import { useT } from '../i18n'
import { useAuth } from '../auth'
import ZadnjiVozac from '../ZadnjiVozac'

// Kamioni koji su napustili radionu (GPS), a nalog je još u radu — s gumbom za završavanje.
export default function IzasliIzRadione() {
  const { t } = useT()
  const { korisnik } = useAuth()
  const nav = useNavigate()
  const [nalozi, setNalozi] = useState(null)
  const [greska, setGreska] = useState('')
  const [radiId, setRadiId] = useState(0)
  const [saljem, setSaljem] = useState(false)
  const [poruka, setPoruka] = useState('')

  const ucitaj = () => api.izasli().then(setNalozi).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])
  useAutoOsvjezi(() => api.izasli().then(setNalozi).catch(() => {}), 15000)

  const zavrsi = async (id) => {
    setRadiId(id); setGreska('')
    try { await api.nalogStatus(id, 'gotov'); ucitaj() }
    catch (e) { setGreska(e.message) } finally { setRadiId(0) }
  }

  const posaljiObavijest = async () => {
    setSaljem(true); setPoruka('')
    try {
      const r = await api.izasliObavijest()
      setPoruka(r.poslano ? t('izasli.poslano', { n: r.broj }) : t('izasli.nemaZaSlanje'))
    } catch (e) { setPoruka(e.message) } finally { setSaljem(false); setTimeout(() => setPoruka(''), 5000) }
  }

  if (greska) return <Layout naslov={t('tab.izasli')}><div className="greska">{greska}</div></Layout>
  if (!nalozi) return <Layout naslov={t('tab.izasli')}><Spinner /></Layout>

  return (
    <Layout naslov={t('tab.izasli')}>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('izasli.opis')}</p>
      {nalozi.length > 0 && (
        <div className="btn-red no-print" style={{ marginBottom: 10 }}>
          <button className="btn sekund mali" disabled={saljem} onClick={posaljiObavijest}>
            {saljem ? '…' : `🔔 ${t('izasli.posaljiObavijest')}`}
          </button>
          {poruka && <span className="meta" style={{ alignSelf: 'center' }}>{poruka}</span>}
        </div>
      )}
      {nalozi.length === 0 ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>{t('izasli.nema')}</p></div>
      ) : (
        nalozi.map((n) => (
          <div className="karta izasli-red" key={n.id}>
            <div className="izasli-info" onClick={() => nav(`/nalozi/${n.id}`)}>
              <div className="izasli-gb">🚚 {n.vozilo?.gb}<ZadnjiVozac gb={n.vozilo?.gb} /></div>
              <div className="meta">{n.broj}{n.vozilo?.registracija ? ` · ${n.vozilo.registracija}` : ''}</div>
              {n.voditelj && <div className="meta">👔 {n.voditelj}</div>}
              {(n.mjesto || n.lat != null) && (
                n.lat != null && n.lon != null ? (
                  <a className="meta izasli-lok" href={`https://www.google.com/maps?q=${n.lat},${n.lon}`}
                    target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()}>
                    📍 {n.mjesto || t('izasli.lokacija')}{n.udaljenost_m != null ? ` · ${(n.udaljenost_m / 1000).toFixed(1)} km` : ''}
                  </a>
                ) : (
                  <div className="meta izasli-lok">📍 {n.mjesto}</div>
                )
              )}
            </div>
            <button className="btn mali izasli-btn" disabled={radiId === n.id} onClick={() => zavrsi(n.id)}>
              {radiId === n.id ? '…' : `✓ ${t('izasli.zavrsi')}`}
            </button>
          </div>
        ))
      )}
      {/* GPS dijagnostika je na serveru samo za voditelja — ostalima bi javila „Nemate ovlasti”. */}
      {korisnik?.uloga === 'voditelj' && <FlotaStatus />}
    </Layout>
  )
}

// Dijagnostika GPS nadzora — pomaže vidjeti zašto obavijest (ni)je stigla.
function FlotaStatus() {
  const { t } = useT()
  const [otvoreno, setOtvoreno] = useState(false)
  const [s, setS] = useState(null)
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)

  const ucitaj = () => api.flotaStatus().then(setS).catch((e) => setGreska(e.message))
  useEffect(() => { if (otvoreno && !s) ucitaj() }, [otvoreno])

  const provjeri = async () => {
    setRadi(true); setGreska('')
    try { const r = await api.flotaProvjeri(); setS(r.status) }
    catch (e) { setGreska(e.message) } finally { setRadi(false) }
  }

  const zivo = s && s.sekundi_od_osvjezenja != null && s.sekundi_od_osvjezenja < (s.interval_s + 60)

  return (
    <div className="karta" style={{ marginTop: 16 }}>
      <div className="fs-glava" onClick={() => setOtvoreno((o) => !o)}>
        <strong>{t('IzasliIzRadione.gpsStatus')}</strong>
        <span className="meta">{otvoreno ? '▲' : '▼'}</span>
      </div>
      {otvoreno && (
        <div style={{ marginTop: 10 }}>
          {greska && <div className="greska">{greska}</div>}
          {!s ? <Spinner /> : (
            <>
              <div className="fs-red"><span>{t('IzasliIzRadione.nadzorKonfiguriran')}</span><b>{s.konfigurirano ? t('IzasliIzRadione.da') : t('IzasliIzRadione.ne')}</b></div>
              <div className="fs-red"><span>{t('IzasliIzRadione.pushServer')}</span><b>{s.push_omogucen ? t('IzasliIzRadione.da') : t('IzasliIzRadione.ne')}</b></div>
              <div className="fs-red">
                <span>{t('IzasliIzRadione.vodjaPush')}</span>
                <b className={s.voditelja_s_pushom ? '' : 'fs-lose'}>{s.voditelja_s_pushom}</b>
              </div>
              <div className="fs-red">
                <span>{t('IzasliIzRadione.zadnjeOsvjezenje')}</span>
                <b className={zivo ? '' : 'fs-lose'}>
                  {s.sekundi_od_osvjezenja == null ? t('IzasliIzRadione.nikad') : t('IzasliIzRadione.prije', { n: s.sekundi_od_osvjezenja })}
                </b>
              </div>
              <div className="fs-red"><span>{t('IzasliIzRadione.brojPozicija')}</span><b>{s.broj_pozicija}</b></div>
              {s.zadnja_greska && <div className="fs-red"><span>{t('IzasliIzRadione.zadnjaGreska')}</span><b className="fs-lose">{s.zadnja_greska}</b></div>}
              <div className="fs-red"><span>{t('IzasliIzRadione.geokrug')}</span><b>{s.radius_m} m</b></div>

              <div className="sekcija-naslov" style={{ marginTop: 12 }}>{t('IzasliIzRadione.naloziURadu', { n: s.aktivni_nalozi.length })}</div>
              {s.aktivni_nalozi.length === 0 ? (
                <p className="meta" style={{ margin: 0 }}>{t('IzasliIzRadione.nemaNaloga')}</p>
              ) : (
                <div className="op-tablica" style={{ overflowX: 'auto' }}>
                  <div className="fs-th"><div>GB</div><div>GPS</div><div>{t('IzasliIzRadione.thUdaljenost')}</div><div>{t('IzasliIzRadione.thVani')}</div><div>{t('IzasliIzRadione.thJavljeno')}</div></div>
                  {s.aktivni_nalozi.map((a) => (
                    <div className="fs-tr" key={a.nalog_id}>
                      <div>{a.gb || '—'}</div>
                      <div>{!a.ima_poziciju ? t('IzasliIzRadione.nemaGps') : a.zastarjelo ? t('IzasliIzRadione.zastarjelo') : 'ok'}</div>
                      <div>{a.udaljenost_m == null ? '—' : `${a.udaljenost_m} m`}</div>
                      <div>{a.vani == null ? '—' : a.vani ? t('IzasliIzRadione.da') : t('IzasliIzRadione.neMalo')}</div>
                      <div>{a.vec_javljeno ? t('IzasliIzRadione.da') : t('IzasliIzRadione.neMalo')}</div>
                    </div>
                  ))}
                </div>
              )}
            </>
          )}
          <div className="btn-red" style={{ marginTop: 12 }}>
            <button className="btn sekund mali" disabled={radi} onClick={provjeri}>{radi ? '…' : t('IzasliIzRadione.provjeri')}</button>
            <button className="btn sekund mali" disabled={radi} onClick={ucitaj}>{t('IzasliIzRadione.osvjezi')}</button>
          </div>
        </div>
      )}
    </div>
  )
}
