import { useEffect, useRef, useState, Fragment } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { api } from '../api'
import { Spinner } from '../ui'
import { useT } from '../i18n'

// Naziv čekanja: jednina kad čeka točno 1; ključ kojeg nema u prijevodima → naziv s Flote / ključ
// (09.12.2026.: novi „c_slobodni" je izašao kao sirovi „TkoStoRadi.c.c_slobodni").
export function cekanjeNaziv(t, kljuc, n, rezerva) {
  if (n === 1) { const k1 = 'TkoStoRadi.c1.' + kljuc; const v1 = t(k1); if (v1 && v1 !== k1) return v1 }
  const k = 'TkoStoRadi.c.' + kljuc; const v = t(k)
  return v && v !== k ? v : (rezerva || kljuc)
}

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

// Opisi upisa stižu iz Flote/RN-a kao hrvatski tekst s podacima („primka · FORCH d.o.o.",
// „slobodan: Ivić Ivo", „prikolica 512 (prikaceno)") — riječi se prevode, podaci ostaju.
const prevediOpis = (s, t) => (s == null ? s : String(s)
  .replace(/^primka · /, `${t('TkoStoRadi.o.primka')} · `)
  .replace(/^slobodan: /, `${t('TkoStoRadi.o.slobodan')}: `)
  .replace(/^zatvoren: /, `${t('TkoStoRadi.o.zatvoren')}: `)
  .replace(/^točenje → /, `${t('TkoStoRadi.o.tocenje')} → `)
  .replace(/prikolica (\S+) \((prikaceno|otkaceno)\)/, (_, g, v) => `${t('TkoStoRadi.o.prikolica')} ${g} (${t('TkoStoRadi.o.' + v)})`)
  .replace(/^skladište( · |$)/, (_, x) => `${t('TkoStoRadi.o.skladiste')}${x}`)
  .replace(/^završio /, `${t('TkoStoRadi.o.zavrsio')} `)
  .replace(/ · korisnik Flote$/, ` · ${t('TkoStoRadi.o.korisnikFlote')}`)
  .replace(/ — treba u portal: /, ` — ${t('TkoStoRadi.o.trebaUPortal')}: `))
const odgovorniTxt = (lista, t) => (lista || []).map((x) => (x.normalize('NFD').replace(/[\u0300-\u036f]/g, '') === 'vozaci' ? t('TkoStoRadi.vozaci') : x)).join(', ')
const ukupnoDanas = (o) => o?.danas_ukupno ?? ((o?.trend || []).length ? o.trend[o.trend.length - 1].broj : 0)

// Popis stavki jednog koraka (Toni 08.12.2026.: „kad stisnem na korak, skroz dolje se pokaže… ružno").
// Na mobitelu se otvara ODMAH ISPOD stisnute kućice (harmonika), na računalu ispod reda kućica + skok do njega.
// Kartica stavke: GB (reg) · broj naloga · kvar · 👤 tko drži · koliko stoji (crveno ako kasni). Dodir → nalog.
const PRVIH = 15
function StavkePopis({ tok, k, t, kad, trajanje, onZatvori, dolje }) {
  const nav = useNavigate()
  const ref = useRef(null)
  const [sve, setSve] = useState(false)
  useEffect(() => {
    // pomakni do popisa da se vidi (blok „nearest" — ne skače ako je već na ekranu)
    const el = ref.current
    if (el && el.offsetParent !== null) el.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }, [])
  const stavke = k.stavke || []
  const vidljive = sve ? stavke : stavke.slice(0, PRVIH)
  const josNa = stavke.length < k.broj && (sve || PRVIH >= stavke.length)   // ostatak nije ni poslan
  return (
    <div ref={ref} className={`tko-popis ${dolje ? 'tko-popis-dolje' : 'tko-popis-inline'}`}>
      <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 6 }}>
        <b style={{ flex: 1, fontSize: 14 }}>{t(`TkoStoRadi.k.${tok.id}.${k.kljuc}`)} · {k.broj}</b>
        <button className="btn mali sekund" onClick={onZatvori} aria-label={t('TkoStoRadi.zatvoriPopis')}>✕</button>
      </div>
      {stavke.length === 0 ? <p className="meta" style={{ margin: 0 }}>{k.broj ? t('TkoStoRadi.samoBroj') : t('TkoStoRadi.nistaNeCeka')}</p> : (
        <>
          {!k.zavrsni && <div className="meta" style={{ marginBottom: 6 }}>{t('TkoStoRadi.najstarijePrvo')}</div>}
          <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
            {[...vidljive].sort((a, b) => k.zavrsni ? 0 : (b.sati ?? -1) - (a.sati ?? -1)).map((s, i) => {
              const kasni = s.kasni || (!k.zavrsni && s.sati != null && s.sati > (k.prag_sati || 1e9))
              const vrijeme = k.zavrsni ? kad(s.od) : trajanje(s.sati)
              const klik = s.nalog_id ? () => nav(`/nalozi/${s.nalog_id}`) : undefined
              const naslov = s.gb ? `GB ${s.gb}` : s.opis
              return (
                <div key={i} className={`tko-stavka${kasni ? ' kasni' : ''}${klik ? ' klik' : ''}`} onClick={klik}
                  role={klik ? 'link' : undefined} title={vrijeme ? t('TkoStoRadi.stoji', { v: vrijeme }) : undefined}>
                  <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8 }}>
                    <div style={{ flex: 1, minWidth: 0 }}>
                      <div style={{ fontWeight: 700, fontSize: 15 }}>
                        {prevediOpis(naslov, t)}{s.gb && s.reg ? <span className="meta" style={{ fontWeight: 400 }}> ({s.reg})</span> : null}
                      </div>
                      {(s.broj || s.kvar) && (
                        <div style={{ fontSize: 13.5, marginTop: 1, overflow: 'hidden', textOverflow: 'ellipsis' }}>
                          {s.broj && <span style={{ color: '#1976d2', fontWeight: 600 }}>{s.broj}</span>}
                          {s.broj && s.kvar ? ' · ' : ''}{s.kvar}
                        </div>
                      )}
                      {s.tko && <div className="meta" style={{ marginTop: 1 }}>👤 {prevediOpis(s.tko, t)}</div>}
                    </div>
                    {vrijeme && <span className={`tko-vrijeme${kasni ? ' kasni' : ''}`}>{kasni ? '⏳ ' : ''}{vrijeme}</span>}
                  </div>
                </div>
              )
            })}
          </div>
          {!sve && stavke.length > PRVIH && (
            <button className="btn mali sekund" style={{ marginTop: 8, width: '100%' }} onClick={() => setSve(true)}>{t('TkoStoRadi.prikaziSve', { n: stavke.length })}</button>
          )}
          {josNa && <p className="meta" style={{ margin: '6px 0 0' }}>{t('TkoStoRadi.josN', { n: k.broj - stavke.length })}</p>}
        </>
      )}
    </div>
  )
}

// Kartica osobe (vlasnik 08.12.2026., prijedlog D) — klik na osobu → njezin dan. Na mobitelu preko
// cijelog ekrana. „otvori →" vodi na mjesto gdje se stavka rješava (RN ili Flota OS).
// DEMO (prodaja): bez poveznica na naš Flota OS.
const DEMO = import.meta.env.MODE === 'demo'
const FLOTA_URL = DEMO ? '' : 'https://bravel-flota-os.fly.dev'
const LINK_CEKANJA = {
  c_narudzbe: '/skladiste/narudzbe', c_nesklad: '/prikapcanje',
  ...(DEMO ? {} : { c_papiri: `${FLOTA_URL}/?s=plan_naloga`, c_tocenja: `${FLOTA_URL}/?s=tankovi` }),
}
const IKONA_MJERE = {
  f_nalozi_poslani: '📤', f_nalozi_upisani: '✏️', f_fakturiranje: '📄', f_zaduzenja: '🔄', f_tocenja_reg: '⛽',
  f_slobodni: '🙋', rn_primke: '📥', rn_izdavanje: '🧰', rn_narudzbe: '📦', rn_prikapcanje: '🔗', rn_pregledi: '🗓', rn_zaduzenja: '📋',
  rn_nalozi: '🆕', rn_statusi: '🔧', rn_zadaci: '✅', x_stara_tablica: '⛔',
}

function OsobaKartica({ o, d, t, kad, trajanje, mjera, razlog, onZatvori }) {
  const p = d?.postavke
  const mob = window.innerWidth < 700
  useEffect(() => {
    const esc = (e) => { if (e.key === 'Escape') onZatvori() }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [onZatvori])
  const glavni = ['zaostaje', 'nista', 'radi'].includes(o.status)
  const boja = glavni ? BOJA[o.status] : BOJA.sivo
  const trend = o.trend || []
  const danas = ukupnoDanas(o)
  const prije = trend.slice(0, -1)
  const prosjek = prije.length ? Math.round(prije.reduce((a, x) => a + x.broj, 0) / prije.length) : 0
  const pon = (() => { const x = new Date(d.sada); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x.toISOString().slice(0, 10) })()
  const tjedan = trend.filter((x) => x.dan >= pon).reduce((a, x) => a + x.broj, 0)
  const ceka = o.ceka || []
  const brojCeka = ceka.reduce((a, c) => a + (c.broj || 0), 0)
  const naj = Math.max(0, ...ceka.map((c) => c.sati || 0))
  const r = o.reakcija
  const max = Math.max(1, ...trend.map((x) => x.broj))

  // današnji upisi + rupe ≥ 2 h od početka radnog vremena
  const redovi = []
  const sada = new Date(d.sada)
  const pocetak = new Date(sada); pocetak.setHours(p?.radno_od ?? 7, 0, 0, 0)
  const kraj = new Date(sada); kraj.setHours(p?.radno_do ?? 15, 0, 0, 0)
  const doSad = sada < kraj ? sada : kraj
  let pret = pocetak
  const rupa = (od, doo, naKraju) => {
    const h = (doo - od) / 3600000
    if (d.radni_dan && h >= 2 && glavni)
      redovi.push({ rupa: true, tekst: t(naKraju ? 'TkoStoRadi.rupaDoSad' : 'TkoStoRadi.rupa', { h: Math.floor(h), m: Math.round((h % 1) * 60) }) })
  }
  for (const e of o.dnevnik || []) {
    const x = new Date(e.t)
    if (x > pret) rupa(pret, x, false)
    redovi.push(e)
    if (x > pret) pret = x
  }
  if (doSad > pret) rupa(pret, doSad, true)

  const plocica = (naslov, v, pod, b) => (
    <div style={{ border: '1px solid var(--rub)', borderRadius: 12, padding: '10px 12px', background: 'var(--karta)' }}>
      <div className="meta" style={{ fontSize: 11.5, letterSpacing: '.04em', margin: 0 }}>{naslov}</div>
      <div style={{ fontSize: mob ? 22 : 26, fontWeight: 800, color: b, marginTop: 2 }}>{v}</div>
      <div className="meta" style={{ margin: 0 }}>{pod}</div>
    </div>
  )
  const okvir = { border: '1px solid var(--rub)', borderRadius: 12, padding: mob ? 10 : 14, background: 'var(--karta)' }
  return (
    <div onClick={onZatvori} style={{ position: 'fixed', inset: 0, zIndex: 3000, background: 'rgba(20,24,32,0.55)', display: 'flex',
      alignItems: 'flex-start', justifyContent: mob ? 'flex-start' : 'center', padding: mob ? 0 : '40px 20px', overflowY: 'auto', boxSizing: 'border-box' }}>
      <div onClick={(e) => e.stopPropagation()} role="dialog" aria-label={o.ime}
        style={{ width: mob ? Math.round(Math.min(window.visualViewport?.width || window.innerWidth, window.innerWidth)) : 'min(1100px, 100%)', maxWidth: '100%', boxSizing: 'border-box', minHeight: mob ? '100%' : 'auto', background: 'var(--pozadina, #f4f6f9)',
          borderRadius: mob ? 0 : 16, padding: mob ? 12 : 18, display: 'flex', flexDirection: 'column', gap: 12, overflowX: 'hidden',
          boxShadow: '0 20px 60px rgba(0,0,0,0.3)' }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 12 }}>
          <span style={{ fontSize: mob ? 30 : 38 }}>{IKONA[o.status] || '⚪'}</span>
          <div style={{ flex: 1, minWidth: 0 }}>
            <div style={{ fontSize: mob ? 21 : 26, fontWeight: 800 }}>{o.ime}</div>
            <div style={{ color: '#1976d2' }}>{o.uloga}</div>
            {o.zaduzen && <div className="meta" style={{ margin: 0 }}>{o.zaduzen}</div>}
          </div>
          {!mob && o.zadnja_prijava && <div className="meta" style={{ textAlign: 'right', margin: 0 }}>{t('TkoStoRadi.zadnjeViden')}<div style={{ fontSize: 16, fontWeight: 700, color: 'var(--tekst)' }}>{kad(o.zadnja_prijava)}</div></div>}
          <button className="btn mali sekund" onClick={onZatvori} aria-label={t('TkoStoRadi.zatvori')}>✕</button>
        </div>
        {mob && o.zadnja_prijava && <div className="meta" style={{ margin: 0 }}>{t('TkoStoRadi.zadnjeViden')}: <b>{kad(o.zadnja_prijava)}</b></div>}
        <div style={{ fontSize: mob ? 15 : 16, fontWeight: 700, padding: '10px 12px', borderRadius: 10, color: o.status === 'zaostaje' ? BOJA.zaostaje : undefined,
          background: `${boja}14`, border: `1px solid ${boja}55` }}>{t('TkoStoRadi.s.' + o.status)} · {razlog(o)}</div>
        <div style={{ display: 'grid', gridTemplateColumns: mob ? 'minmax(0,1fr) minmax(0,1fr)' : 'repeat(4, minmax(0,1fr))', gap: 10 }}>
          {plocica(t('TkoStoRadi.pDanas'), danas, t('TkoStoRadi.pDanasPod', { n: prosjek }), danas >= prosjek && danas > 0 ? BOJA.radi : danas ? BOJA.nista : (d.radni_dan ? BOJA.zaostaje : BOJA.sivo))}
          {plocica(t('TkoStoRadi.pTjedan'), tjedan, t('TkoStoRadi.pTjedanPod'), 'var(--tekst)')}
          {plocica(t('TkoStoRadi.pCeka'), brojCeka, brojCeka ? t('TkoStoRadi.pCekaPod', { v: trajanje(naj) }) : t('TkoStoRadi.pNista'), brojCeka ? (ceka.some((c) => c.kasni) ? BOJA.zaostaje : BOJA.nista) : BOJA.radi)}
          {plocica(t('TkoStoRadi.pReakcija'), r ? trajanje(r.sati) : '—', r ? t('TkoStoRadi.pReakcijaPod', { sto: t('TkoStoRadi.rk.' + r.kljuc), v: trajanje(r.cilj_sati) }) : t('TkoStoRadi.pReakcijaNema'), r ? (r.los ? BOJA.zaostaje : BOJA.radi) : BOJA.sivo)}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: mob ? 'minmax(0,1fr)' : 'minmax(0,1fr) minmax(0,1fr)', gap: 12, alignItems: 'start' }}>
          <div style={okvir}>
            <h3 style={{ marginTop: 0 }}>{t('TkoStoRadi.danasPoRedu')}</h3>
            {o.status === 'odsutan' ? <p className="meta">{t('TkoStoRadi.danasOdsutan')}</p> : (
              <div style={{ maxHeight: mob ? 'none' : 420, overflowY: 'auto' }}>
                {redovi.length === 0 && <p className="meta">{t('TkoStoRadi.danasNema')}</p>}
                {redovi.map((e, i) => e.rupa ? (
                  <div key={i} style={{ fontSize: 13, color: o.status === 'zaostaje' ? BOJA.zaostaje : '#ed6c02', padding: '4px 0 4px 54px' }}>⋯ {e.tekst}</div>
                ) : (
                  <div key={i} style={{ display: 'flex', gap: 10, fontSize: 13.5, padding: '4px 0', borderBottom: '1px solid var(--rub)' }}>
                    <span className="meta" style={{ width: 44, margin: 0 }}>{(() => { const x = new Date(e.t); return `${dvije(x.getHours())}:${dvije(x.getMinutes())}` })()}</span>
                    <span>{IKONA_MJERE[e.m] || '•'}</span>
                    <span style={{ flex: 1, minWidth: 0 }}>{prevediOpis(e.o, t) || mjera(e.m)}{e.o ? <span className="meta"> · {mjera(e.m)}</span> : null}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
          <div style={{ display: 'flex', flexDirection: 'column', gap: 12 }}>
            <div style={okvir}>
              <h3 style={{ marginTop: 0 }}>{t('TkoStoRadi.cekaNaNjega', { n: brojCeka })}</h3>
              {ceka.length === 0 && <p className="meta" style={{ color: BOJA.radi }}>{t('TkoStoRadi.nistaNaNjega')}</p>}
              {ceka.map((c) => (
                <div key={c.kljuc} style={{ marginBottom: 8 }}>
                  <div style={{ display: 'flex', gap: 8, alignItems: 'baseline', fontSize: 13, fontWeight: 700, color: c.kasni ? BOJA.zaostaje : '#ed6c02' }}>
                    <span style={{ flex: 1 }}>⏳ {c.broj} × {cekanjeNaziv(t, c.kljuc, c.broj, c.naziv)}</span>
                    {LINK_CEKANJA[c.kljuc] && <a href={LINK_CEKANJA[c.kljuc]} target={LINK_CEKANJA[c.kljuc].startsWith('http') ? '_blank' : undefined} rel="noreferrer"
                      style={{ color: '#1976d2', fontSize: 12.5, textDecoration: 'none', whiteSpace: 'nowrap' }}>{t('TkoStoRadi.otvori')}</a>}
                  </div>
                  {(c.stavke || []).slice(0, 8).map((s, i) => {
                    const kasni = s.sati != null && s.sati > (p?.prag_sati ?? 4)
                    return (
                      <div key={i} style={{ display: 'flex', gap: 8, fontSize: 13, padding: '5px 8px', marginTop: 4, borderRadius: 8, border: '1px solid var(--rub)' }}>
                        <span style={{ flex: 1, minWidth: 0 }}>{prevediOpis(s.opis, t)}</span>
                        {s.sati != null && <span style={{ whiteSpace: 'nowrap', fontWeight: 700, fontSize: 12, borderRadius: 5, padding: '1px 6px',
                          color: kasni ? '#fff' : '#b26a00', background: kasni ? BOJA.zaostaje : '#f9a82522' }}>⏳ {trajanje(s.sati)}</span>}
                      </div>
                    )
                  })}
                  {(c.stavke || []).length > 8 && <p className="meta">{t('TkoStoRadi.josN', { n: c.stavke.length - 8 })}</p>}
                </div>
              ))}
            </div>
            <div style={okvir}>
              <h3 style={{ margin: 0 }}>{t('TkoStoRadi.graf')}</h3>
              <p className="meta" style={{ margin: 0 }}>{t('TkoStoRadi.grafPod')}</p>
              <div style={{ display: 'flex', gap: 6, alignItems: 'flex-end', height: 120, paddingTop: 10 }}>
                {trend.map((x, i) => {
                  const zadnji = i === trend.length - 1
                  return (
                    <div key={x.dan} style={{ flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4, fontSize: 11, color: 'var(--sivo)' }}>
                      <b style={{ color: 'var(--tekst)', fontSize: 12 }}>{x.broj}</b>
                      <div style={{ width: '100%', height: Math.max(3, (x.broj / max) * 70), borderRadius: '4px 4px 0 0', background: zadnji ? '#ed6c02' : '#1976d288' }} />
                      <span>{zadnji ? t('TkoStoRadi.danas') : `${x.dan.slice(8, 10)}.${x.dan.slice(5, 7)}.`}</span>
                    </div>
                  )
                })}
              </div>
            </div>
          </div>
        </div>
        {r && <p className="meta" style={{ fontSize: 11.5, margin: 0 }}>{t('TkoStoRadi.reakcijaOpis', { sto: t('TkoStoRadi.rk.' + r.kljuc), n: r.n })}</p>}
      </div>
    </div>
  )
}

// Prijedlog B — „Današnji dan po satima" (vlasnik 08.12.2026.), isti kao u Flota OS-u: „Gdje šteka sada"
// + red po osobi (ime/uloga/razlog · crta 07–16 h s ikonicom za svaki današnji upis, šrafirano ≥ 2 h
// bez upisa, „sada" · što čeka na njega, 7 radnih dana, reakcija). Samo pravi podaci iz /tko-sto-radi.
const SAT_OD = 7, SAT_DO = 16
const PRAZNINA_H = 2
const SRAF = (b) => `repeating-linear-gradient(135deg, ${b}55 0 5px, transparent 5px 10px)`
const LEGENDA = ['rn_primke', 'rn_prikapcanje', 'f_zaduzenja', 'rn_pregledi', 'f_nalozi_poslani', 'f_fakturiranje', 'rn_nalozi', 'rn_statusi', 'rn_zadaci']
const naCrti = (x) => Math.max(0, Math.min(100, ((x.getHours() + x.getMinutes() / 60 - SAT_OD) / (SAT_DO - SAT_OD)) * 100))
const istiDan = (a, b) => a.toDateString() === b.toDateString()
const satMin = (x) => `${dvije(x.getHours())}:${dvije(x.getMinutes())}`

function praznine(o, d) {
  const sada = new Date(d.sada)
  if (!d.radni_dan || ['odsutan', 'neradni', 'nema_mjerenja'].includes(o.status)) return []
  const pocetak = new Date(sada); pocetak.setHours(SAT_OD, 0, 0, 0)
  const kraj = new Date(sada); kraj.setHours(SAT_DO, 0, 0, 0)
  const doSad = sada < kraj ? sada : kraj
  if (doSad <= pocetak) return []
  const tocke = (o.dnevnik || []).map((e) => new Date(e.t)).filter((x) => istiDan(x, sada) && x > pocetak && x < doSad).sort((a, b) => a - b)
  const out = []
  let pret = pocetak
  for (const x of [...tocke, doSad]) {
    if ((x - pret) / 3600000 >= PRAZNINA_H) out.push({ od: pret, do: x, h: (x - pret) / 3600000 })
    if (x > pret) pret = x
  }
  return out
}

function DanPoSatima({ d, t, trajanje, mjera, razlog, onOsoba }) {
  const mob = window.innerWidth < 760
  const sada = new Date(d.sada)
  const sadaPos = naCrti(sada)
  const sadaNaCrti = sada.getHours() >= SAT_OD && sada.getHours() < SAT_DO
  const steka = []
  for (const tok of d.tokovi || []) for (const k of tok.koraci || []) if (k.stanje === 'steka') steka.push({ tok, k })
  const sati = Array.from({ length: SAT_DO - SAT_OD + 1 }, (_, i) => SAT_OD + i)
  // zaokruži na cijele minute PRIJE dijeljenja (inače „5 h 60 min”)
  const hm = (h) => { const m = Math.round(h * 60); return { h: Math.floor(m / 60), m: dvije(m % 60) } }
  return (
    <>
      <div className="karta">
        <h3 style={{ marginTop: 0 }}>{t('TkoStoRadi.stekaSada')}</h3>
        {steka.length === 0 ? <p className="meta" style={{ color: BOJA.radi }}>{t('TkoStoRadi.stekaNigdje')}</p> : (
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8 }}>
            {steka.map(({ tok, k }) => (
              <div key={`${tok.id}:${k.kljuc}`} style={{ border: `2px solid ${BOJA.zaostaje}`, background: '#d32f2f0d', borderRadius: 10, padding: '7px 12px', fontSize: 14 }}>
                <b style={{ color: BOJA.zaostaje, fontSize: 17 }}>{k.broj}</b> {t(`TkoStoRadi.k.${tok.id}.${k.kljuc}`)}
                {k.najdulje_sati != null && <span className="meta"> · {t('TkoStoRadi.najdulje', { v: trajanje(k.najdulje_sati) })}</span>}
                {(k.odgovorni || []).length > 0 && <span> · 👤 {odgovorniTxt(k.odgovorni, t)}</span>}
              </div>
            ))}
          </div>
        )}
      </div>
      <div className="karta">
        <h3 style={{ marginTop: 0, marginBottom: 2 }}>{t('TkoStoRadi.satiNaslov')}</h3>
        <p className="meta" style={{ marginTop: 0 }}>{t('TkoStoRadi.satiOpis', { h: PRAZNINA_H })}</p>
        {!mob && (
          <div className="meta" style={{ display: 'grid', gridTemplateColumns: '250px minmax(0,1fr) 290px', gap: 14, fontSize: 11, letterSpacing: '.06em', padding: '0 10px 4px', margin: 0 }}>
            <span>{t('TkoStoRadi.satiOsoba')}</span><span>{t('TkoStoRadi.satiDanas')}</span><span>{t('TkoStoRadi.satiDesno')}</span>
          </div>
        )}
        <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
          {(d.osobe || []).map((o) => {
            const glavni = ['zaostaje', 'nista', 'radi'].includes(o.status)
            const boja = glavni ? BOJA[o.status] : BOJA.sivo
            const crveno = o.status === 'zaostaje'
            const danasnji = (o.dnevnik || []).filter((e) => istiDan(new Date(e.t), sada))
            const rupe = praznine(o, d)
            const prijava = o.zadnja_prijava && istiDan(new Date(o.zadnja_prijava), sada) ? new Date(o.zadnja_prijava) : null
            const trend = o.trend || []
            const danas = ukupnoDanas(o)
            const prije = trend.slice(0, -1)
            const prosjek = prije.length ? Math.round(prije.reduce((a, x) => a + x.broj, 0) / prije.length) : 0
            const max = Math.max(1, ...trend.map((x) => x.broj))
            const ceka = o.ceka || []
            const brojCeka = ceka.reduce((a, c) => a + (c.broj || 0), 0)
            const glavno = [...ceka].sort((a, b) => (b.kasni - a.kasni) || ((b.sati || 0) - (a.sati || 0)))[0]
            const r = o.reakcija
            const bojaRupe = crveno ? BOJA.zaostaje : '#ed6c02'
            return (
              <div key={o.id} onClick={() => onOsoba(o.id)} title={t('TkoStoRadi.njegovDan')}
                style={{ display: 'grid', gridTemplateColumns: mob ? 'minmax(0,1fr)' : '250px minmax(0,1fr) 290px', gap: mob ? 8 : 14, alignItems: 'center',
                  padding: 10, borderRadius: 10, cursor: 'pointer', borderTop: '1px solid var(--rub)', borderRight: '1px solid var(--rub)',
                  borderBottom: '1px solid var(--rub)', borderLeft: `4px solid ${boja}`,
                  background: crveno ? '#d32f2f0a' : 'var(--karta)', opacity: glavni ? 1 : 0.8 }}>
                <div style={{ display: 'flex', gap: 10, alignItems: 'flex-start', minWidth: 0 }}>
                  <span style={{ width: 16, height: 16, borderRadius: '50%', background: boja, flex: '0 0 auto', marginTop: 4 }} />
                  <div style={{ minWidth: 0 }}>
                    <div style={{ fontSize: 16, fontWeight: 700 }}>{o.ime}</div>
                    <div className="meta" style={{ color: '#1976d2', margin: 0 }}>{o.uloga}</div>
                    <div style={{ fontSize: 12.5, marginTop: 2, fontWeight: crveno || o.status === 'nista' ? 700 : 400,
                      color: crveno ? BOJA.zaostaje : o.status === 'nista' ? '#b26a00' : undefined }}>{razlog(o)}</div>
                  </div>
                </div>
                <div style={{ overflowX: mob ? 'auto' : 'visible', WebkitOverflowScrolling: 'touch' }}>
                  <div style={{ position: 'relative', height: 46, minWidth: mob ? 560 : 0, margin: '0 8px' }}>
                    <div style={{ position: 'absolute', left: 0, right: 0, top: 20, height: 2, background: 'var(--rub)' }} />
                    {sadaNaCrti && <div style={{ position: 'absolute', left: `${sadaPos}%`, right: 0, top: 6, height: 30, background: 'rgba(0,0,0,0.05)', borderRadius: 4 }} />}
                    {sati.map((h) => (
                      <span key={h} className="meta" style={{ position: 'absolute', left: `${((h - SAT_OD) / (SAT_DO - SAT_OD)) * 100}%`, top: 30, transform: 'translateX(-50%)', fontSize: 10.5, margin: 0 }}>{dvije(h)}</span>
                    ))}
                    {rupe.map((x, i) => (
                      <div key={i} title={t('TkoStoRadi.rupa', hm(x.h))} style={{ position: 'absolute', left: `${naCrti(x.od)}%`, width: `${naCrti(x.do) - naCrti(x.od)}%`, top: 12, height: 18,
                        borderRadius: 4, border: `1px solid ${bojaRupe}88`, background: SRAF(bojaRupe), display: 'flex', alignItems: 'center', justifyContent: 'center', overflow: 'hidden' }}>
                        {/* kraći natpis kad je rupa uska — da se tekst ne odreže (puni tekst je u title) */}
                        {naCrti(x.do) - naCrti(x.od) > 10 && <span style={{ fontSize: 10.5, background: 'rgba(255,255,255,0.85)', padding: '0 5px', borderRadius: 3, whiteSpace: 'nowrap' }}>
                          {naCrti(x.do) - naCrti(x.od) > 30 ? t('TkoStoRadi.prazninaTekst', hm(x.h)) : `${hm(x.h).h} h ${hm(x.h).m} min`}</span>}
                      </div>
                    ))}
                    {prijava && <span title={`${t('TkoStoRadi.otvorioPortal')} ${satMin(prijava)}`} style={{ position: 'absolute', left: `${naCrti(prijava)}%`, top: 15, width: 10, height: 10,
                      background: '#7c8aa5', transform: 'translateX(-50%) rotate(45deg)' }} />}
                    {danasnji.map((e, i) => (
                      <span key={i} title={`${satMin(new Date(e.t))} · ${mjera(e.m)}${e.o ? ` · ${prevediOpis(e.o, t)}` : ''}`}
                        style={{ position: 'absolute', left: `${naCrti(new Date(e.t))}%`, top: 9, transform: 'translateX(-50%)', width: 22, height: 22, borderRadius: '50%',
                          border: `2px solid ${e.m === 'x_stara_tablica' ? '#d32f2f' : '#1976d2'}`, background: e.m === 'x_stara_tablica' ? '#fde7e7' : '#fff', display: 'flex', alignItems: 'center', justifyContent: 'center', fontSize: 11 }}>
                        {IKONA_MJERE[e.m] || '•'}
                      </span>
                    ))}
                    {sadaNaCrti && (
                      <div style={{ position: 'absolute', left: `${sadaPos}%`, top: 0, bottom: 12, width: 2, background: '#ed6c02' }}>
                        <span style={{ position: 'absolute', top: -2, left: 4, fontSize: 10, color: '#ed6c02' }}>{t('TkoStoRadi.sada')}</span>
                      </div>
                    )}
                  </div>
                </div>
                <div style={{ fontSize: 12.5, display: 'flex', flexDirection: 'column', gap: 4 }}>
                  {brojCeka ? (
                    <div style={{ color: glavno?.kasni ? BOJA.zaostaje : '#ed6c02', fontWeight: 700 }}>
                      ⏳ {brojCeka} {cekanjeNaziv(t, glavno?.kljuc, brojCeka, glavno?.naziv)}{glavno?.sati != null ? ` · ${t('TkoStoRadi.najstarije', { v: trajanje(glavno.sati) })}` : ''}
                    </div>
                  ) : <div className="meta" style={{ margin: 0 }}>{t('TkoStoRadi.nistaKratko')}</div>}
                  <div style={{ display: 'flex', alignItems: 'flex-end', gap: 8 }}>
                    <div style={{ display: 'flex', alignItems: 'flex-end', gap: 3, height: 26 }}>
                      {trend.map((x, i) => (
                        <div key={x.dan} title={`${i === trend.length - 1 ? t('TkoStoRadi.danas') : `${x.dan.slice(8, 10)}.${x.dan.slice(5, 7)}.`}: ${x.broj}`}
                          style={{ width: 9, height: Math.max(2, (x.broj / max) * 26), borderRadius: '2px 2px 0 0', background: i === trend.length - 1 ? '#ed6c02' : '#1976d288' }} />
                      ))}
                    </div>
                    <span className="meta" style={{ margin: 0 }}>{t('TkoStoRadi.danas')} <b style={{ color: 'var(--tekst)' }}>{danas}</b> {t('TkoStoRadi.upisa')} · {t('TkoStoRadi.prosjDan', { n: prosjek })}</span>
                  </div>
                  <div className="meta" style={{ margin: 0 }}>
                    {r ? <>⏱ {t('TkoStoRadi.rk.' + r.kljuc)}: {t('TkoStoRadi.prosj')} <b style={{ color: r.los ? BOJA.zaostaje : BOJA.radi }}>{trajanje(r.sati)}</b> ({t('TkoStoRadi.cilj', { v: trajanje(r.cilj_sati) })})</>
                      : t('TkoStoRadi.reakcijaNemaKratko')}
                  </div>
                </div>
              </div>
            )
          })}
        </div>
        <div className="meta" style={{ display: 'flex', flexWrap: 'wrap', gap: '6px 16px', marginTop: 12, fontSize: 12 }}>
          {LEGENDA.map((k) => <span key={k}>{IKONA_MJERE[k]} {mjera(k)}</span>)}
          <span><span style={{ display: 'inline-block', width: 9, height: 9, background: '#7c8aa5', transform: 'rotate(45deg)', marginRight: 5 }} />{t('TkoStoRadi.otvorioPortal')}</span>
          <span><span style={{ display: 'inline-block', width: 22, height: 10, background: SRAF('#ed6c02'), border: '1px solid #ed6c0288', verticalAlign: 'middle', marginRight: 5 }} />{t('TkoStoRadi.legPraznina', { h: PRAZNINA_H })}</span>
          <span><span style={{ display: 'inline-block', width: 2, height: 12, background: '#ed6c02', verticalAlign: 'middle', marginRight: 5 }} />{t('TkoStoRadi.sada')}</span>
        </div>
      </div>
    </>
  )
}

export default function TkoStoRadi() {
  const { t, jezik } = useT()
  const broj = (x) => x.toLocaleString(jezik === 'hr' ? 'hr-HR' : 'en-GB', { maximumFractionDigits: 1 })
  const [d, setD] = useState(null)
  const [greska, setGreska] = useState('')
  const [ucitava, setUcitava] = useState(false)
  const [otvoren, setOtvoren] = useState(null)
  const [clanovi, setClanovi] = useState(false)
  const [osobaId, setOsobaId] = useState(null)   // otvorena kartica osobe
  // „Pregled" (A+D) | „Dan po satima" (prijedlog B) — izbor se pamti na uređaju
  const [pogled, setPogled] = useState(() => { try { return localStorage.getItem('tko_pogled') || 'pregled' } catch { return 'pregled' } })
  const promijeniPogled = (v) => { setPogled(v); try { localStorage.setItem('tko_pogled', v) } catch { /* bez spremanja */ } }

  const ucitaj = async (osvjezi = false) => {
    setUcitava(true)
    try {
      const x = await api.tkoStoRadi(osvjezi)
      // osoba koja nije u popisu uloga (upisala u staru tablicu) — oznaka uloge na jeziku korisnika
      if (x?.osobe) x.osobe = x.osobe.map((o) => (o.id < 0 ? { ...o, uloga: t('TkoStoRadi.nijeUPopisu') } : o))
      setD(x); setGreska('')
    } catch (e) { setGreska(e.message) }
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
        return t('TkoStoRadi.rCeka', { n: r.broj, sto: cekanjeNaziv(t, r.kljuc, r.broj), v: trajanje(r.sati), prag: trajanje(p?.prag_sati) })
      case 'danas':
        return t('TkoStoRadi.rDanas', { sto: (r.mjere || []).map((m) => `${m.danas} ${mjera(m.kljuc)}`).join(' · ') })
      case 'nista':
        if ((o.ostalo || []).length) return t('TkoStoRadi.rNistaOstalo', { sto: o.ostalo.map((m) => `${m.danas} ${mjera(m.kljuc)}`).join(' · ') })
        return r.zadnje ? t('TkoStoRadi.rNistaZadnje', { v: kad(r.zadnje) }) : t('TkoStoRadi.rNistaTjedan')
      case 'odsutan':
        return t('TkoStoRadi.rOdsutan', { v: t('TkoStoRadi.ods.' + (['GO', 'BO', 'PD', 'RD'].includes(r.kod) ? r.kod : 'OS')) })
      case 'neradni':
        return t('TkoStoRadi.rNeradni')
      case 'nema_mjerenja':
        return t('TkoStoRadi.rNemaMjerenja')
      case 'rn_nedostupan':
        return t('TkoStoRadi.rNeZnamo')
      case 'stara_tablica':
        return t('TkoStoRadi.rStaraTablica', { sto: (r.tablice || []).join(', '), v: kad(r.zadnje), gdje: (r.portal || []).join(', ') })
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
      <p className="meta mob-skrij" style={{ marginTop: 0 }}>{t('TkoStoRadi.opis')}</p>
      {greska && <div className="greska">⚠ {greska}</div>}
      {d?.zastarjelo && <div className="greska">⚠ {t('TkoStoRadi.zastarjelo')}</div>}
      {d && !d.rn_dostupan && <div className="greska">⚠ {t('TkoStoRadi.rnNedostupan')}</div>}
      {!d && !greska && <Spinner />}

      <div role="tablist" style={{ display: 'flex', border: '1px solid #1976d266', borderRadius: 10, overflow: 'hidden', marginBottom: 10, maxWidth: 420 }}>
        {[['pregled', t('TkoStoRadi.pogledPregled')], ['sati', t('TkoStoRadi.pogledSati')]].map(([k, txt]) => (
          <button key={k} role="tab" aria-selected={pogled === k} onClick={() => promijeniPogled(k)}
            style={{ flex: 1, background: pogled === k ? '#1976d2' : 'transparent', color: pogled === k ? '#fff' : '#1976d2', border: 'none',
              padding: '9px 12px', cursor: 'pointer', fontSize: 14, fontWeight: pogled === k ? 700 : 500 }}>
            {txt}
          </button>
        ))}
      </div>

      {d && (
        <div className="karta" style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
          {cip(z.zaostaje || 0, t('TkoStoRadi.zZaostaje'), BOJA.zaostaje)}
          {cip(z.nista || 0, t('TkoStoRadi.zNista'), BOJA.nista)}
          {cip(z.radi || 0, t('TkoStoRadi.zRadi'), BOJA.radi)}
          {(z.odsutan || 0) + (z.ostalo || 0) > 0 && cip((z.odsutan || 0) + (z.ostalo || 0), t('TkoStoRadi.zOstalo'), BOJA.sivo)}
          <div className="meta" style={{ width: '100%' }}>{t('TkoStoRadi.stanje', { v: kad(d.sada) })}</div>
        </div>
      )}

      {/* ⛔ upisi u stare Google tablice (08.12.2026.) — vidi se u oba pogleda */}
      {d && (d.stare_tablice || []).length > 0 && (
        <div className="karta" style={{ border: `2px solid ${d.stare_tablice.some((u) => !u.dozvoljeno) ? '#d32f2f' : '#9e9e9e'}`, background: d.stare_tablice.some((u) => !u.dozvoljeno) ? '#d32f2f10' : '#9e9e9e10', animation: d.stare_tablice.some((u) => !u.dozvoljeno) ? 'tkoPuls 2.4s ease-in-out infinite' : 'none' }}>
          <h3 style={{ color: d.stare_tablice.some((u) => !u.dozvoljeno) ? '#d32f2f' : '#757575', marginTop: 0 }}>
            {t('TkoStoRadi.stareNaslov', { n: d.stare_tablice.filter((u) => !u.dozvoljeno).length })}
            {d.stare_tablice.some((u) => u.dozvoljeno) ? t('TkoStoRadi.stareJosDozvoljeno', { n: d.stare_tablice.filter((u) => u.dozvoljeno).length }) : ''}</h3>
          <p className="meta">{t('TkoStoRadi.stareOpis')}</p>
          {[...d.stare_tablice].reverse().map((u) => (
            <div key={u.id} onClick={() => { const o = (d.osobe || []).find((x) => (x.stara_tablica || []).some((s) => s.id === u.id)); if (o) setOsobaId(o.id) }}
              style={{ display: 'flex', flexWrap: 'wrap', gap: '2px 10px', fontSize: 14, padding: '5px 8px', borderRadius: 8, background: '#fff', marginTop: 4, cursor: 'pointer' }}>
              <span className="meta" style={{ margin: 0 }}>{satMin(new Date(u.kada))}</span>
              <b>{u.osoba}</b>
              <span>→ {u.naziv}</span>
              {u.dozvoljeno
                ? <span className="meta" style={{ margin: 0 }}>{t('TkoStoRadi.stareDozvoljeno')}</span>
                : <span style={{ color: '#1976d2' }}>{t('TkoStoRadi.stareTreba', { v: u.portal })}</span>}
            </div>
          ))}
        </div>
      )}

      {d && pogled === 'sati' && <DanPoSatima d={d} t={t} trajanje={trajanje} mjera={mjera} razlog={razlog} onOsoba={setOsobaId} />}

      {d && pogled !== 'sati' && (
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
                              {(k.odgovorni || []).length > 0 && <span className="meta" style={{ display: 'block', color: '#1976d2' }}>👤 {odgovorniTxt(k.odgovorni, t)}</span>}
                              {k.najdulje_sati != null && k.broj > 0 && (
                                <span className="meta" style={{ display: 'block', color: k.stanje === 'steka' ? '#d32f2f' : undefined, fontWeight: k.stanje === 'steka' ? 700 : 400 }}>
                                  {t('TkoStoRadi.najdulje', { v: trajanje(k.najdulje_sati) })}{k.stanje === 'steka' ? ' · ' + t('TkoStoRadi.tuSteka') : ''}
                                </span>
                              )}
                            </span>
                            <span className="tko-strelica-otv" aria-hidden="true">{akt ? '▴' : '▾'}</span>
                          </button>
                          {akt && <StavkePopis key={'i' + kljuc} tok={tok} k={k} t={t} kad={kad} trajanje={trajanje} onZatvori={() => setOtvoren(null)} />}
                        </Fragment>
                      )
                    })}
                  </div>
                )}
                {otv && <StavkePopis key={'d' + otvoren} dolje tok={tok} k={otv} t={t} kad={kad} trajanje={trajanje} onZatvori={() => setOtvoren(null)} />}
              </div>
            )
          })}
        </div>
      )}

      {d && pogled !== 'sati' && (
        <div className="tko-osobe">
          {(d.osobe || []).map((o) => {
            const glavni = ['zaostaje', 'nista', 'radi'].includes(o.status)
            const boja = glavni ? BOJA[o.status] : BOJA.sivo
            return (
              <div key={o.id} className="karta" onClick={(e) => { if (!e.target.closest('button')) setOsobaId(o.id) }}
                style={{ borderLeft: `5px solid ${boja}`, opacity: glavni ? 1 : 0.75, background: o.status === 'zaostaje' ? '#d32f2f0a' : undefined, margin: 0, cursor: 'pointer' }}>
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
                {(o.ostalo || []).length > 0 && o.razlog?.tip !== 'nista' && (
                  <p className="meta">{t(o.grupa ? 'TkoStoRadi.ostaliUpisi' : 'TkoStoRadi.izvanZaduzenja', { sto: o.ostalo.map((m) => `${m.danas} ${mjera(m.kljuc)}`).join(' · ') })}</p>
                )}
                {!['odsutan', 'nema_mjerenja'].includes(o.status) && (
                  <p className="meta">{t('TkoStoRadi.ukupnoDanas', { n: ukupnoDanas(o) })}</p>
                )}
                {(glavni ? o.ceka || [] : []).filter((c) => !(o.razlog?.tip === 'ceka' && o.razlog.kljuc === c.kljuc)).map((c) => (
                  <p key={c.kljuc} className="meta" style={{ color: c.kasni ? '#d32f2f' : '#ed6c02' }}>⏳ {c.broj} × {cekanjeNaziv(t, c.kljuc, c.broj, c.naziv)}{c.sati != null ? ' · ' + trajanje(c.sati) : ''}</p>
                ))}
                <p className="meta" style={{ fontSize: 11.5, display: 'flex', justifyContent: 'space-between', gap: 8 }}>
                  <span>{o.zadnja_prijava ? t('TkoStoRadi.zadnjePortal', { v: kad(o.zadnja_prijava) }) : ''}</span>
                  <span style={{ color: '#1976d2', whiteSpace: 'nowrap' }}>{t('TkoStoRadi.njegovDan')}</span>
                </p>
              </div>
            )
          })}
        </div>
      )}
      {d && osobaId != null && (d.osobe || []).some((o) => o.id === osobaId) && (
        <OsobaKartica o={d.osobe.find((o) => o.id === osobaId)} d={d} t={t} kad={kad} trajanje={trajanje} mjera={mjera}
          razlog={razlog} onZatvori={() => setOsobaId(null)} />
      )}
      {d && <p className="meta" style={{ fontSize: 11.5 }}>{t('TkoStoRadi.podnozje', { od: p?.radno_od, do: p?.radno_do, prag: trajanje(p?.prag_sati) })}</p>}
    </Layout>
  )
}
