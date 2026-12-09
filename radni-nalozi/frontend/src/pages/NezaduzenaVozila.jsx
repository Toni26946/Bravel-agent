import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner, useAutoOsvjezi } from '../ui'
import { useT } from '../i18n'
import ZadnjiVozac from '../ZadnjiVozac'

// Aktivni nalozi čije je vozilo "nezadužena šlepa" (prikolica bez kompozicije — iz Flota OS-a).
export default function NezaduzenaVozila() {
  const { t } = useT()
  const nav = useNavigate()
  const [d, setD] = useState(null)
  const [greska, setGreska] = useState('')

  const ucitaj = () => api.nezaduzena().then(setD).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj() }, [])
  useAutoOsvjezi(() => api.nezaduzena().then(setD).catch(() => {}), 60000)

  if (greska) return <Layout naslov={t('tab.nezaduzena')}><div className="greska">{greska}</div></Layout>
  if (!d) return <Layout naslov={t('tab.nezaduzena')}><Spinner /></Layout>

  const prikolice = d.prikolice || []
  return (
    <Layout naslov={t('tab.nezaduzena')}>
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('nezaduzena.opis')}</p>
      {!d.dostupno ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>{t('nezaduzena.nedostupno')}</p></div>
      ) : prikolice.length === 0 ? (
        <div className="karta"><p className="meta" style={{ margin: 0 }}>{t('nezaduzena.nema')}</p></div>
      ) : (
        <>
          <div className="sekcija-naslov" style={{ marginTop: 0 }}>{prikolice.length} {t('nezaduzena.slobodnih')}</div>
          {prikolice.map((p) => (
            <div
              className={'karta izasli-red' + (p.nalog_id ? '' : ' nz-bez')}
              key={p.gb}
              onClick={() => p.nalog_id && nav(`/nalozi/${p.nalog_id}`)}
            >
              <div className="izasli-info">
                <div className="izasli-gb">🛻 {p.gb}<ZadnjiVozac gb={p.gb} /></div>
                <div className="meta">
                  {[p.tip, p.reg].filter(Boolean).join(' · ') || '—'}
                  {p.nalog_id
                    ? ` · ${p.broj} (${t('status.' + p.status)})`
                    : ` · ${t('nezaduzena.nijeURadionici')}`}
                </div>
                <div className="meta nz-lokacija">
                  📍 {p.lokacija ? p.lokacija : <span className="nz-nema-lok">{t('nezaduzena.nemaLokacije')}</span>}
                </div>
              </div>
            </div>
          ))}
        </>
      )}
      <Dijagnostika />
    </Layout>
  )
}

// Zašto je prazno: što Flota OS vraća za svako vozilo u radu.
function Dijagnostika() {
  const { t } = useT()
  const [otvoreno, setOtvoreno] = useState(false)
  const [d, setD] = useState(null)
  const [greska, setGreska] = useState('')

  const ucitaj = () => api.nezaduzenaDijagnostika().then(setD).catch((e) => setGreska(e.message))
  useEffect(() => { if (otvoreno && !d) ucitaj() }, [otvoreno])

  return (
    <div className="karta" style={{ marginTop: 16 }}>
      <div className="fs-glava" onClick={() => setOtvoreno((o) => !o)}>
        <strong>{t('NezaduzenaVozila.zastoPrazno')}</strong><span className="meta">{otvoreno ? '▲' : '▼'}</span>
      </div>
      {otvoreno && (
        <div style={{ marginTop: 10 }}>
          {greska && <div className="greska">{greska}</div>}
          {!d ? <Spinner /> : (
            <>
              <div className="fs-red"><span>{t('NezaduzenaVozila.flotaKonf')}</span><b>{d.flota_konfigurirano ? t('NezaduzenaVozila.daVel') : t('NezaduzenaVozila.neVel')}</b></div>
              {d.probe && (['nezaduzene', 'zaduzenje']).map((k) => {
                const p = d.probe[k]
                if (!p) return null
                const ok = p.status === 200
                return (
                  <div className="fs-red" key={k} style={{ display: 'block' }}>
                    <span>{t('NezaduzenaVozila.proba', { k })}</span>{' '}
                    <b className={ok ? '' : 'fs-lose'}>
                      {p.status != null ? `HTTP ${p.status}` : (p.greska || t('NezaduzenaVozila.greskaMalo'))}
                    </b>
                    {!ok && p.tijelo && (
                      <div className="meta" style={{ marginTop: 2, wordBreak: 'break-word' }}>{p.tijelo}</div>
                    )}
                  </div>
                )
              })}
              {/* Bulk popis svih slobodnih šlepa iz Flote */}
              {!d.bulk ? (
                <div className="fs-red"><span>Flota /nezaduzene-prikolice</span><b className="fs-lose">{t('NezaduzenaVozila.bulkNedostupno')}</b></div>
              ) : (
                <>
                  <div className="fs-red"><span>{t('NezaduzenaVozila.slobodnihSlepa')}</span><b>{d.bulk.broj}</b></div>
                  <div className="fs-red"><span>{t('NezaduzenaVozila.vozilaUMapi')}</span><b>{d.bulk.dijag?.total_gb ?? '—'}</b></div>
                  <div className="fs-red"><span>{t('NezaduzenaVozila.klasPrikolica')}</span><b>{d.bulk.dijag?.prikolica_ukupno ?? '—'}</b></div>
                  <div className="fs-red"><span>{t('NezaduzenaVozila.prikolicaSReg')}</span><b>{d.bulk.dijag?.prikolica_s_reg ?? '—'}</b></div>
                  <div className="fs-red"><span>{t('NezaduzenaVozila.prikopcano')}</span><b>{d.bulk.dijag?.mobilisis_parova ?? '—'}</b></div>
                  <div className="fs-red"><span>{t('NezaduzenaVozila.prikopcanihZauzete')}</span><b>{d.bulk.dijag?.zauzete ?? '—'}</b></div>
                  {d.bulk.dijag?.tipovi && (
                    <div className="fs-red" style={{ display: 'block' }}>
                      <span>{t('NezaduzenaVozila.tipoviVozila')}</span>
                      <div className="meta" style={{ marginTop: 4 }}>
                        {Object.entries(d.bulk.dijag.tipovi).sort((a, b) => b[1] - a[1]).map(([k, v]) => `${k}: ${v}`).join(' · ')}
                      </div>
                    </div>
                  )}
                </>
              )}
              <div className="sekcija-naslov" style={{ margin: '10px 0 4px' }}>{t('NezaduzenaVozila.vozilaURadu', { n: d.broj_aktivnih })}</div>
              {d.stavke.length === 0 && <p className="meta" style={{ margin: '8px 0 0' }}>{t('NezaduzenaVozila.nemaNaloga')}</p>}
              {d.stavke.map((s) => (
                <div className="fs-red" key={s.nalog_id} style={{ display: 'block' }}>
                  <b>{s.gb || '—'}</b> <span className="meta">({s.broj})</span>
                  {' — '}
                  {!s.zaduzenje
                    ? <span className="fs-lose">{t('NezaduzenaVozila.flotaNeVraca')}</span>
                    : <span>{t('NezaduzenaVozila.zaduzenjeInfo', {
                      tip: s.zaduzenje.tip || '—',
                      pr: s.zaduzenje.prikolica ? t('NezaduzenaVozila.daVel') : t('NezaduzenaVozila.neMalo'),
                      zad: s.zaduzenje.zaduzeno ? t('NezaduzenaVozila.daVel') : t('NezaduzenaVozila.neMalo'),
                    })}{s.zaduzenje.kamion ? t('NezaduzenaVozila.kamionUz', { k: s.zaduzenje.kamion }) : ''}</span>}
                  {s.nezaduzena_slepa && <b className="fs-lose"> {t('NezaduzenaVozila.nezaduzenaSlepa')}</b>}
                </div>
              ))}
            </>
          )}
          <div className="btn-red" style={{ marginTop: 10 }}>
            <button className="btn sekund mali" onClick={ucitaj}>{t('NezaduzenaVozila.osvjezi')}</button>
          </div>
        </div>
      )}
    </div>
  )
}
