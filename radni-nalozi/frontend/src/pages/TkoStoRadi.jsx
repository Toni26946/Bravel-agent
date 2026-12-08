import { useEffect, useState, Fragment } from 'react'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'

// 👥 TKO ŠTO RADI (Toni 08.12.2026.) — isti prikaz kao u Flota OS-u. Izračun je u Floti
// (`GET /api/tko-sto-radi` ovdje je samo posrednik); uloge se uređuju u Flota OS-u.
// Gore zbir i živi dijagram tijeka (crveno + pulsira gdje šteka; klik na kućicu → stavke),
// dolje osobe: 🔴 zaostaje prvi, pa 🟡 danas ništa, pa 🟢 radi, pa sivo.
// Nazivi mjerenja i koraka prevode se po ključu; uloga i „zadužen" su podaci (upisuje ih administrator).

const BOJA = { zaostaje: '#d32f2f', nista: '#f9a825', radi: '#2e7d32', sivo: '#9aa3b2' }
const IKONA = { zaostaje: '🔴', nista: '🟡', radi: '🟢' }
const STANJE_BOJA = { steka: '#d32f2f', ceka: '#ed6c02', ok: '#2e7d32', protok: '#1976d2' }
const KORACI = {
  radiona: ['prijavljeno', 'otvoren', 'dodijeljen', 'u_radu', 'ceka_dio', 'gotov'],
  dijelovi: ['zahtjev', 'naruceno', 'stiglo', 'izdano'],
  transport: ['poslan', 'vozi', 'papiri', 'evidentirano'],
  vozac: ['promjene', 'prikapcanje', 'nesklad'],
}

const dvije = (n) => String(n).padStart(2, '0')

export default function TkoStoRadi() {
  const { t, jezik } = useT()
  const broj = (x) => x.toLocaleString(jezik === 'hr' ? 'hr-HR' : 'en-GB', { maximumFractionDigits: 1 })
  const [d, setD] = useState(null)
  const [greska, setGreska] = useState('')
  const [ucitava, setUcitava] = useState(false)
  const [otvoren, setOtvoren] = useState(null)
  const [clanovi, setClanovi] = useState(false)
  const [tz, setTz] = useState(null)   // Tonijevi zadaci — samo Toni i tata (ostalima backend vrati 403)

  const ucitaj = async (osvjezi = false) => {
    setUcitava(true)
    try { setD(await api.tkoStoRadi(osvjezi)); setGreska('') } catch (e) { setGreska(e.message) }
    try { setTz(await api.tonijeviZadaci(osvjezi)) } catch (e) { if (e.status === 403) setTz(null) }
    setUcitava(false)
  }
  useEffect(() => {
    ucitaj()
    const i = setInterval(() => ucitaj(), 60000)
    return () => clearInterval(i)
  }, []) // eslint-disable-line react-hooks/exhaustive-deps

  const p = d?.postavke
  const kad = (iso) => {
    if (!iso) return ''
    const x = new Date(iso)
    if (Number.isNaN(x.getTime())) return ''
    const sat = `${dvije(x.getHours())}:${dvije(x.getMinutes())}`
    if (x.toDateString() === new Date().toDateString()) return t('TkoStoRadi.danasU', { v: sat })
    return `${dvije(x.getDate())}.${dvije(x.getMonth() + 1)}.${x.getFullYear()}. ${sat}`
  }
  const trajanje = (h) => {
    if (h == null) return ''
    const dan = Math.max(1, (p?.radno_do ?? 15) - (p?.radno_od ?? 7))
    if (h < 1) return t('TkoStoRadi.min', { n: Math.max(1, Math.round(h * 60)) })
    if (h < dan) return t('TkoStoRadi.sati', { n: broj(Math.round(h * 10) / 10) })
    return t('TkoStoRadi.dana', { n: broj(Math.round((h / dan) * 10) / 10) })
  }
  const mjera = (k) => t('TkoStoRadi.m.' + k)
  const razlog = (o) => {
    const r = o.razlog || {}
    switch (r.tip) {
      case 'ceka':
        if (r.kljuc === 'c_nesklad') return t('TkoStoRadi.rNesklad', { n: r.broj })
        return t('TkoStoRadi.rCeka', { n: r.broj, sto: t('TkoStoRadi.c.' + r.kljuc), v: trajanje(r.sati), prag: trajanje(p?.prag_sati) })
      case 'danas':
        return t('TkoStoRadi.rDanas', { sto: (r.mjere || []).map((m) => `${m.danas} ${mjera(m.kljuc)}`).join(' · ') })
      case 'nista':
        return r.zadnje ? t('TkoStoRadi.rNistaZadnje', { v: kad(r.zadnje) }) : t('TkoStoRadi.rNistaTjedan')
      case 'odsutan':
        return t('TkoStoRadi.rOdsutan', { v: t('TkoStoRadi.ods.' + (['GO', 'BO', 'PD', 'RD'].includes(r.kod) ? r.kod : 'OS')) })
      case 'neradni':
        return t('TkoStoRadi.rNeradni')
      case 'nema_mjerenja':
        return t('TkoStoRadi.rNemaMjerenja')
      case 'rn_nedostupan':
        return t('TkoStoRadi.rNeZnamo')
      case 'grupa':
        return t('TkoStoRadi.rGrupa', { a: r.radilo, b: r.prisutno, n: r.zadataka }) + (r.odsutno ? ' · ' + t('TkoStoRadi.rOdsutno', { n: r.odsutno }) : '')
      default:
        return ''
    }
  }

  const z = d?.zbir || {}
  const cip = (broj, tekst, boja) => (
    <div style={{ display: 'flex', alignItems: 'baseline', gap: 8, padding: '8px 14px', borderRadius: 12, border: `1px solid ${boja}55`, background: `${boja}12`, flex: '1 1 40%' }}>
      <span style={{ fontSize: 28, fontWeight: 800, color: boja, lineHeight: 1 }}>{broj}</span>
      <span style={{ fontSize: 14 }}>{tekst}</span>
    </div>
  )

  const akcija = (
    <button className="btn mali sekund" disabled={ucitava} onClick={() => ucitaj(true)} title={t('TkoStoRadi.osvjezi')}>{ucitava ? '…' : '↻'}</button>
  )

  return (
    <Layout naslov={t('TkoStoRadi.naslov')} akcija={akcija} siroko>
      <style>{'@keyframes tkoPuls { 0%,100% { box-shadow: 0 0 0 0 rgba(211,47,47,0.5); } 50% { box-shadow: 0 0 0 8px rgba(211,47,47,0); } }'}</style>
      <p className="meta" style={{ marginTop: 0 }}>{t('TkoStoRadi.opis')}</p>
      {greska && <div className="greska">⚠ {greska}</div>}
      {d?.zastarjelo && <div className="greska">⚠ {t('TkoStoRadi.zastarjelo')}</div>}
      {d && !d.rn_dostupan && <div className="greska">⚠ {t('TkoStoRadi.rnNedostupan')}</div>}
      {!d && !greska && <Spinner />}

      {d && (
        <div className="karta" style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          {cip(z.zaostaje || 0, t('TkoStoRadi.zZaostaje'), BOJA.zaostaje)}
          {cip(z.nista || 0, t('TkoStoRadi.zNista'), BOJA.nista)}
          {cip(z.radi || 0, t('TkoStoRadi.zRadi'), BOJA.radi)}
          {(z.odsutan || 0) + (z.ostalo || 0) > 0 && cip((z.odsutan || 0) + (z.ostalo || 0), t('TkoStoRadi.zOstalo'), BOJA.sivo)}
          <div className="meta" style={{ width: '100%' }}>{t('TkoStoRadi.stanje', { v: kad(d.sada) })}</div>
        </div>
      )}

      {tz && (
        <div className="karta">
          <h3>{t('TkoStoRadi.tzNaslov')}</h3>
          <p className="meta">{t('TkoStoRadi.tzOpis')}{tz.zastarjelo ? ' · ' + t('TkoStoRadi.tzZastarjelo') : ''}</p>
          {!tz.dostupno ? <p className="meta">{t('TkoStoRadi.tzNedostupno')}</p> : (
            <div className="tko-tz">
              {[['radi', '#ed6c02'], ['napravljeno', '#2e7d32'], ['treba', '#1976d2']].map(([k, boja]) => (
                <div key={k} style={{ border: `1px solid ${boja}55`, borderTop: `3px solid ${boja}`, borderRadius: 10, padding: '8px 10px' }}>
                  <div style={{ fontWeight: 700, color: boja, marginBottom: 6 }}>{t('TkoStoRadi.tz.' + k)} · {(tz[k] || []).length}</div>
                  {(tz[k] || []).length === 0 && <p className="meta">—</p>}
                  <div style={{ maxHeight: 340, overflowY: 'auto' }}>
                    {(tz[k] || []).map((x, i) => (
                      <div key={i} style={{ fontSize: 13.5, borderBottom: '1px solid var(--rub)', padding: '4px 0' }}>
                        <div>{x.tekst}</div>
                        <div className="meta" style={{ color: '#1976d2' }}>👤 {x.tko}{x.projekt ? ' · ' + x.projekt : ''}{x.kada ? ' · ' + kad(x.kada) : ''}</div>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {d && (
        <div className="karta">
          <h3>{t('TkoStoRadi.tijekNaslov')}</h3>
          <p className="meta">{t('TkoStoRadi.tijekOpis')}</p>
          {(d.tokovi || []).map((tok) => {
            const otv = tok.koraci.find((k) => otvoren === `${tok.id}:${k.kljuc}`)
            return (
              <div key={tok.id} style={{ border: `1px solid ${tok.steka ? '#d32f2f66' : 'var(--rub)'}`, borderRadius: 12, padding: 10, marginTop: 10, background: tok.steka ? '#d32f2f08' : 'transparent' }}>
                <div style={{ fontWeight: 700, marginBottom: 8 }}>
                  {t('TkoStoRadi.tok.' + tok.id)} {tok.steka && <span style={{ color: '#d32f2f', fontSize: 13 }}>● {t('TkoStoRadi.steka')}</span>}
                </div>
                {!tok.dostupno ? <p className="meta">{t('TkoStoRadi.nemaPodataka')}</p> : (
                  <div className="tko-tok">
                    {tok.koraci.map((k, i) => {
                      const b = STANJE_BOJA[k.stanje] || STANJE_BOJA.ok
                      const kljuc = `${tok.id}:${k.kljuc}`
                      const akt = otvoren === kljuc
                      return (
                        <Fragment key={k.kljuc}>
                          {i > 0 && <div className="tko-strelica" />}
                          <button className="tko-kucica" onClick={() => setOtvoren(akt ? null : kljuc)}
                            style={{ borderColor: k.stanje === 'steka' || akt ? b : b + '55', background: k.stanje === 'steka' ? '#d32f2f14' : akt ? '#1976d210' : 'var(--karta)',
                              animation: k.stanje === 'steka' ? 'tkoPuls 1.6s ease-in-out infinite' : 'none' }}>
                            <span style={{ fontSize: 26, fontWeight: 800, color: k.broj ? b : 'var(--sivo)', lineHeight: 1, minWidth: 34 }}>{k.broj}</span>
                            <span style={{ flex: 1, minWidth: 0 }}>
                              <span style={{ display: 'block', fontSize: 13.5, fontWeight: 600 }}>{t(`TkoStoRadi.k.${tok.id}.${k.kljuc}`)}</span>
                              {(k.odgovorni || []).length > 0 && <span className="meta" style={{ display: 'block', color: '#1976d2' }}>👤 {k.odgovorni.join(', ')}</span>}
                              {k.najdulje_sati != null && k.broj > 0 && (
                                <span className="meta" style={{ display: 'block', color: k.stanje === 'steka' ? '#d32f2f' : undefined, fontWeight: k.stanje === 'steka' ? 700 : 400 }}>
                                  {t('TkoStoRadi.najdulje', { v: trajanje(k.najdulje_sati) })}{k.stanje === 'steka' ? ' · ' + t('TkoStoRadi.tuSteka') : ''}
                                </span>
                              )}
                            </span>
                          </button>
                        </Fragment>
                      )
                    })}
                  </div>
                )}
                {otv && (
                  <div style={{ marginTop: 10, borderLeft: '3px solid #1976d2', paddingLeft: 10 }}>
                    <div style={{ fontWeight: 700, fontSize: 14, marginBottom: 4 }}>{t(`TkoStoRadi.k.${tok.id}.${otv.kljuc}`)} · {otv.broj}</div>
                    {(otv.stavke || []).length === 0 ? <p className="meta">{otv.broj ? t('TkoStoRadi.samoBroj') : t('TkoStoRadi.nistaNeCeka')}</p> : (
                      <div style={{ maxHeight: 320, overflowY: 'auto' }}>
                        {otv.stavke.map((s, i) => {
                          const kasni = s.kasni || (!otv.zavrsni && s.sati != null && s.sati > (otv.prag_sati || 1e9))
                          return (
                            <div key={i} style={{ display: 'flex', gap: 10, fontSize: 13, borderBottom: '1px solid var(--rub)', padding: '3px 0' }}>
                              <span style={{ flex: 1 }}>{kasni ? '🔴 ' : ''}{s.opis}</span>
                              <span className="meta" style={{ whiteSpace: 'nowrap', color: kasni ? '#d32f2f' : undefined }}>{otv.zavrsni ? kad(s.od) : trajanje(s.sati)}</span>
                            </div>
                          )
                        })}
                        {otv.broj > otv.stavke.length && <p className="meta">{t('TkoStoRadi.josN', { n: otv.broj - otv.stavke.length })}</p>}
                      </div>
                    )}
                  </div>
                )}
              </div>
            )
          })}
        </div>
      )}

      {d && (
        <div className="tko-osobe">
          {(d.osobe || []).map((o) => {
            const glavni = ['zaostaje', 'nista', 'radi'].includes(o.status)
            const boja = glavni ? BOJA[o.status] : BOJA.sivo
            return (
              <div key={o.id} className="karta" style={{ borderLeft: `5px solid ${boja}`, opacity: glavni ? 1 : 0.75, background: o.status === 'zaostaje' ? '#d32f2f0a' : undefined, margin: 0 }}>
                <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
                  <span style={{ fontSize: 26 }}>{IKONA[o.status] || '⚪'}</span>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    <div style={{ fontSize: 18, fontWeight: 700 }}>{o.ime}</div>
                    <div className="meta" style={{ color: '#1976d2' }}>{o.uloga}</div>
                  </div>
                  <span style={{ fontSize: 11, fontWeight: 700, color: boja, border: `1px solid ${boja}`, borderRadius: 6, padding: '2px 6px', whiteSpace: 'nowrap' }}>{t('TkoStoRadi.s.' + o.status)}</span>
                </div>
                <div style={{ marginTop: 8, fontSize: 15, fontWeight: o.status === 'zaostaje' ? 700 : 500, color: o.status === 'zaostaje' ? BOJA.zaostaje : undefined }}>{razlog(o)}</div>
                {o.zaduzen && <p className="meta">{t('TkoStoRadi.zaduzen')}: {o.zaduzen}</p>}
                {o.grupa ? (
                  <>
                    <button className="btn mali sekund" style={{ marginTop: 4 }} onClick={() => setClanovi(!clanovi)}>
                      {clanovi ? t('TkoStoRadi.sakrijMeh') : t('TkoStoRadi.prikaziMeh', { n: (o.clanovi || []).length })}
                    </button>
                    {clanovi && (
                      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(auto-fill, minmax(150px, 1fr))', gap: '2px 10px', marginTop: 6, fontSize: 13 }}>
                        {(o.clanovi || []).map((c, i) => (
                          <span key={i} className={c.odsutan ? 'meta' : undefined}>{c.odsutan ? '⚪' : c.danas > 0 ? '🟢' : '🟡'} {c.ime}{c.danas > 0 ? ` · ${c.danas}` : ''}</span>
                        ))}
                      </div>
                    )}
                  </>
                ) : (
                  (o.mjere || []).length > 0 && (
                    <p className="meta">
                      {o.mjere.map((m) => t('TkoStoRadi.mjeraRed', { sto: mjera(m.kljuc), d: m.danas ?? '?', w: m.tjedan ?? '?' })).join(' · ')}
                    </p>
                  )
                )}
                {(glavni ? o.ceka || [] : []).filter((c) => !(o.razlog?.tip === 'ceka' && o.razlog.kljuc === c.kljuc)).map((c) => (
                  <p key={c.kljuc} className="meta" style={{ color: c.kasni ? '#d32f2f' : '#ed6c02' }}>⏳ {c.broj} × {t('TkoStoRadi.c.' + c.kljuc)}{c.sati != null ? ' · ' + trajanje(c.sati) : ''}</p>
                ))}
                {o.zadnja_prijava && <p className="meta" style={{ fontSize: 11.5 }}>{t('TkoStoRadi.zadnjePortal', { v: kad(o.zadnja_prijava) })}</p>}
              </div>
            )
          })}
        </div>
      )}
      {d && <p className="meta" style={{ fontSize: 11.5 }}>{t('TkoStoRadi.podnozje', { od: p?.radno_od, do: p?.radno_do, prag: trajanje(p?.prag_sati) })}</p>}
    </Layout>
  )
}
