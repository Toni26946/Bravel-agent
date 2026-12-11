// 🗺 Karta radione (Toni 07.12.2026.): živa karta kao u Flota OS-u, ali za radionu — bez
// novca, tura i financija. Crveno = u 10 dana ističe registracija (bilo gdje) ili periodični
// pregled (samo u HR). Klik na kamion → što na njemu treba napraviti (nalozi, zadaci, dijelovi, servis).
import { useEffect, useMemo, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'
import Layout from '../Layout'
import { api } from '../api'
import { useT } from '../i18n'

const OSVJEZI_MS = 30000
const PODLOGA = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}'
const esc = (s) => String(s ?? '').replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]))
const dmy = (iso) => { const m = /(\d{4})-(\d{2})-(\d{2})/.exec(iso || ''); return m ? `${m[3]}.${m[2]}.${m[1]}.` : '—' }
const km = (m) => (m == null ? '—' : m >= 1000 ? `${(m / 1000).toFixed(m >= 100000 ? 0 : 1).replace('.', ',')} km` : `${Math.round(m)} m`)
const norm = (s) => String(s || '').toLowerCase().normalize('NFD').replace(/[̀-ͯ]/g, '').replace(/[\s-]/g, '')

// Što piše u oblačiću (08.12.2026.): GB, ime vozača (bez vozača → GB) ili oboje. Pamti se na uređaju.
const OZNAKE = ['gb', 'vozac', 'oboje']
const OZNAKA_KLJUC = 'karta.oznaka'
const procitajOznaku = () => {
  try { const o = localStorage.getItem(OZNAKA_KLJUC); return OZNAKE.includes(o) ? o : 'gb' } catch { return 'gb' }
}
function tekstOznake(v, oznaka) {
  const vozac = String(v.vozac || '').trim()
  if (oznaka === 'vozac' && vozac) return esc(vozac)
  if (oznaka === 'oboje' && vozac) return `${esc(v.gb)} · ${esc(vozac)}`
  return esc(v.gb)
}

function ikona(v, odabran, oznaka) {
  const crv = v.crveno && v.crveno.length
  const boja = crv ? '#d62026' : v.motor ? '#1a9a55' : '#ffffff'
  const tekst = crv || v.motor ? '#fff' : '#10131f'
  const o = v.otvoreno
  const znacke = (o && o.zadaci ? `<span class="kr-z">🔧${o.zadaci}</span>` : '') + (o && o.ceka_dio ? '<span class="kr-z">⏸</span>' : '')
  const strelica = v.motor && v.smjer != null
    ? `<span class="kr-str" style="transform:rotate(${Number(v.smjer) || 0}deg)">▲</span>` : ''
  const kamo = v.kamo ? `<div class="kr-kamo">→ ${esc(v.kamo.ime)}</div>` : ''
  const html = `<div class="kr-pin${odabran ? ' kr-odab' : ''}" style="background:${boja};color:${tekst}">`
    + `${strelica}<b>${tekstOznake(v, oznaka)}</b>${crv ? ' ❗' : ''}${znacke}${kamo}</div>`
  return L.divIcon({ className: 'kr-ikona', html, iconSize: null, iconAnchor: [18, 14] })
}

export default function Karta() {
  const { t } = useT()
  const nav = useNavigate()
  const mapRef = useRef(null)
  const divRef = useRef(null)
  const markeri = useRef({})
  const linija = useRef(null)
  const [data, setData] = useState(null)
  const [greska, setGreska] = useState('')
  const [q, setQ] = useState('')
  const [odab, setOdab] = useState(null)       // gb
  const [detalj, setDetalj] = useState(null)   // /karta/vozilo/{gb}
  const [samoCrvena, setSamoCrvena] = useState(false)
  const [oznaka, setOznakaS] = useState(procitajOznaku)
  const setOznaka = (o) => { setOznakaS(o); try { localStorage.setItem(OZNAKA_KLJUC, o) } catch { /* privatni način */ } }

  // Karta od ruba do ruba (kao 3D radiona / Plan): ugasi vanjski skrol i rubove.
  useEffect(() => {
    const el = document.querySelector('.sadrzaj')
    if (!el) return
    const prev = { overflow: el.style.overflow, padding: el.style.padding, maxWidth: el.style.maxWidth }
    el.classList.add('puni-ekran')   // 📱 mobitel: ostavi mjesta donjoj navigaciji
    el.style.overflow = 'hidden'; el.style.padding = '0'; el.style.maxWidth = 'none'
    return () => { el.classList.remove('puni-ekran'); el.style.overflow = prev.overflow; el.style.padding = prev.padding; el.style.maxWidth = prev.maxWidth }
  }, [])

  const ucitaj = () => api.karta().then((d) => { setData(d); setGreska('') }).catch((e) => setGreska(e.message))
  useEffect(() => { ucitaj(); const id = setInterval(ucitaj, OSVJEZI_MS); return () => clearInterval(id) }, [])

  // Karta (jednom).
  useEffect(() => {
    if (mapRef.current || !divRef.current) return
    const m = L.map(divRef.current, { zoomControl: false, tap: true }).setView([45.85, 16.2], 8)
    L.control.zoom({ position: 'bottomright' }).addTo(m)
    const esri = () => L.tileLayer(PODLOGA, { maxZoom: 19, attribution: 'Tiles © Esri' })
    let podloga = esri().addTo(m)
    mapRef.current = m
    setTimeout(() => m.invalidateSize(), 200)
    // 🗺 Google karta (Veljko #606, Toni 11.12.2026.): sesiju daje server (ključ = fly secret
    // GOOGLE_MAPS_KLJUC); bez ključa, iznad mjesečnog praga ili kad pločice ne dolaze → ostaje Esri.
    let ugaseno = false
    let povuceno = 0
    api.kartaGoogleSesija().then((gs) => {
      if (ugaseno || !gs || !gs.session || mapRef.current !== m) return
      const g = L.tileLayer(`https://tile.googleapis.com/v1/2dtiles/{z}/{x}/{y}?session=${encodeURIComponent(gs.session)}&key=${encodeURIComponent(gs.kljuc)}`,
        { maxZoom: 21, maxNativeZoom: 21, attribution: 'Karta © Google' })
      g.on('tileload', () => { povuceno += 1 })
      let greske = 0
      g.on('tileerror', () => {
        // potrošena kvota / odbijen ključ: bez ovoga bi karta ostala siva → natrag na Esri
        if (++greske < 6 || g._zamijenjen || mapRef.current !== m) return
        g._zamijenjen = true
        try { m.removeLayer(g); podloga = esri().addTo(m).bringToBack() } catch { /* karta je nestala */ }
      })
      m.removeLayer(podloga)
      podloga = g.addTo(m).bringToBack()
    }).catch(() => { /* ostaje Esri */ })
    // potrošnja Google pločica → server (mjesečni prag), svakih 20 s
    const dojavi = () => {
      if (!povuceno) return
      const n = povuceno; povuceno = 0
      api.kartaGooglePotrosnja(n).catch(() => { povuceno += n })
    }
    const id = setInterval(dojavi, 20000)
    return () => { ugaseno = true; clearInterval(id); dojavi(); m.remove(); mapRef.current = null; markeri.current = {} }
  }, [])

  const filtrirana = useMemo(() => {
    const qn = norm(q)
    return (data?.vozila || []).filter((v) => (!samoCrvena || (v.crveno && v.crveno.length))
      && (!qn || norm(v.gb).includes(qn) || norm(v.reg).includes(qn) || norm(v.vozac).includes(qn)))
  }, [data, q, samoCrvena])

  // Markeri.
  useEffect(() => {
    const m = mapRef.current
    if (!m || !data) return
    const vidljivi = new Set()
    for (const v of filtrirana) {
      if (v.lat == null) continue
      vidljivi.add(v.gb)
      const ik = ikona(v, odab === v.gb, oznaka)
      let mk = markeri.current[v.gb]
      if (!mk) {
        mk = L.marker([v.lat, v.lon], { icon: ik, riseOnHover: true }).addTo(m)
        mk.on('click', () => setOdab(v.gb))
        markeri.current[v.gb] = mk
      } else {
        mk.setLatLng([v.lat, v.lon]); mk.setIcon(ik)
      }
      mk.setZIndexOffset(odab === v.gb ? 1000 : (v.crveno && v.crveno.length ? 500 : 0))
    }
    for (const [gb, mk] of Object.entries(markeri.current)) {
      if (!vidljivi.has(gb)) { mk.remove(); delete markeri.current[gb] }
    }
    if (data.radiona && !markeri.current.__radiona) {
      markeri.current.__radiona = L.marker([data.radiona.lat, data.radiona.lon], {
        icon: L.divIcon({ className: 'kr-ikona', html: `<div class="kr-radiona">🏭 ${esc(t('Karta.radiona'))}</div>`, iconSize: null }),
        interactive: false,
      }).addTo(m)
      vidljivi.add('__radiona')
    }
  }, [data, filtrirana, odab, oznaka, t])

  // Odabrani: prozorčić + linija do odredišta.
  useEffect(() => {
    const m = mapRef.current
    if (linija.current) { linija.current.remove(); linija.current = null }
    setDetalj(null)
    if (!odab) return
    api.kartaVozilo(odab).then(setDetalj).catch((e) => setDetalj({ greska: e.message }))
    const v = (data?.vozila || []).find((x) => x.gb === odab)
    if (m && v && v.kamo) {
      linija.current = L.layerGroup([
        L.polyline([[v.lat, v.lon], [v.kamo.lat, v.kamo.lon]], { color: '#1565c0', weight: 4, dashArray: '8 8', opacity: 0.85 }),
        L.marker([v.kamo.lat, v.kamo.lon], { icon: L.divIcon({ className: 'kr-ikona', html: `<div class="kr-cilj">🏁 ${esc(v.kamo.ime)}</div>`, iconSize: null }) }),
      ]).addTo(m)
    }
    if (m && v && v.lat != null) {
      // Kamion (i odredište) moraju ostati vidljivi uz prozorčić: desno na računalu, dolje na mobitelu.
      const sirok = window.innerWidth >= 900
      const tocke = [[v.lat, v.lon], ...(v.kamo ? [[v.kamo.lat, v.kamo.lon]] : [])]
      m.fitBounds(L.latLngBounds(tocke), {
        paddingTopLeft: [40, 90],
        paddingBottomRight: sirok ? [440, 40] : [40, Math.round(window.innerHeight * 0.62) + 30],
        maxZoom: Math.max(m.getZoom(), 10), animate: true,
      })
    }
  }, [odab])   // eslint-disable-line react-hooks/exhaustive-deps

  const nadji = (e) => {
    e.preventDefault()
    if (filtrirana.length) setOdab(filtrirana[0].gb)
  }
  const brojCrvenih = (data?.vozila || []).filter((v) => v.crveno && v.crveno.length).length
  const razlog = (c) => (c.vrsta === 'registracija'
    ? (c.dana < 0 ? t('Karta.regIstekla', { datum: dmy(c.datum) }) : t('Karta.regIstice', { datum: dmy(c.datum), n: c.dana }))
    : (c.dana < 0 ? t('Karta.pregledIstekao', { datum: dmy(c.datum) }) : t('Karta.pregledIstice', { datum: dmy(c.datum), n: c.dana })))

  return (
    <Layout naslov={t('Karta.naslov')}>
      <div className="kr-wrap">
        <div ref={divRef} className="kr-map" />
        <form className="kr-alati" onSubmit={nadji}>
          <input value={q} onChange={(e) => setQ(e.target.value)} placeholder={t('Karta.trazi')} aria-label={t('Karta.trazi')} />
          <button type="button" className={'kr-cip' + (samoCrvena ? ' on' : '')} onClick={() => setSamoCrvena(!samoCrvena)}>
            ❗ {t('Karta.crvena', { n: brojCrvenih })}
          </button>
          <div className="kr-oznaka" role="group" aria-label={t('Karta.oznaka')}>
            <span>{t('Karta.oznaka')}:</span>
            {OZNAKE.map((o) => (
              <button key={o} type="button" className={oznaka === o ? 'on' : ''} aria-pressed={oznaka === o}
                onClick={() => setOznaka(o)}>{t('Karta.oznaka_' + o)}</button>
            ))}
          </div>
          <span className="kr-info">
            {data ? t('Karta.vozila', { n: filtrirana.length }) : '…'}
            {data?.zastarjelo ? ` · ⚠ ${t('Karta.zastarjelo')}` : ''}
          </span>
        </form>
        {q && filtrirana.length > 0 && filtrirana.length <= 8 && !odab && (
          <div className="kr-popis">
            {filtrirana.map((v) => (
              <button key={v.gb} type="button" onClick={() => setOdab(v.gb)}>
                <b>GB {v.gb}</b> {v.reg ? `· ${v.reg}` : ''} {v.vozac ? `· ${v.vozac}` : ''}
              </button>
            ))}
          </div>
        )}
        {greska && <div className="kr-greska">{greska}</div>}
        <div className="kr-legenda">
          <span><i style={{ background: '#1a9a55' }} />{t('Karta.lVozi')}</span>
          <span><i style={{ background: '#fff', border: '1px solid #999' }} />{t('Karta.lStoji')}</span>
          <span><i style={{ background: '#d62026' }} />{t('Karta.lCrveno')}</span>
        </div>

        {odab && (
          <div className="kr-panel" role="dialog" aria-label={`GB ${odab}`}>
            <button type="button" className="kr-zatvori" onClick={() => setOdab(null)} aria-label={t('common.zatvori')}>✕</button>
            {!detalj ? <p>…</p> : detalj.greska ? <p className="greska">{detalj.greska}</p> : (
              <>
                <h3 className="kr-gb">GB {detalj.gb} <span>{detalj.naziv || ''}</span></h3>
                <div className="kr-meta">
                  {detalj.reg && <span>🔖 {detalj.reg}</span>}
                  <span>🧑‍✈️ {detalj.vozac || t('Karta.nemaVozaca')}</span>
                  <span>🚛 {detalj.prikolica ? `GB ${detalj.prikolica}` : t('Karta.bezPrikolice')}</span>
                  <span>🏭 {t('Karta.odRadione', { d: km(detalj.udaljenost_m) })}</span>
                  {detalj.mjesto && <span>📍 {detalj.mjesto}</span>}
                </div>
                {(() => { const v = (data?.vozila || []).find((x) => x.gb === odab); return v && v.kamo
                  ? <div className="kr-kamo-red">🏁 {t('Karta.kamoIde', { mjesto: v.kamo.ime })}</div> : null })()}
                <div className="kr-rokovi">
                  <div className={detalj.crveno?.some((c) => c.vrsta === 'registracija') ? 'crv' : ''}>
                    {t('Karta.registracija')}: <b>{dmy(detalj.registracija_istek)}</b></div>
                  <div className={detalj.crveno?.some((c) => c.vrsta === 'pregled') ? 'crv' : ''}>
                    {t('Karta.pregled')}: <b>{dmy(detalj.periodicki_do)}</b></div>
                  {(detalj.crveno || []).map((c, i) => <div key={i} className="crv">❗ {razlog(c)}</div>)}
                </div>

                <h4>{t('Karta.trebaNapraviti')}</h4>
                {!detalj.nalozi.length && !detalj.dijelovi.length && <p className="meta">{t('Karta.nemaOtvorenih')}</p>}
                {detalj.nalozi.map((n) => (
                  <div key={n.id} className="kr-nalog">
                    <div className="kr-nalog-gl">
                      <b>{n.broj}</b> <span className="meta">{t('status.' + n.status)}</span>
                      <button type="button" className="btn mali" onClick={() => nav(`/nalozi/${n.id}`)}>{t('Karta.otvoriNalog')}</button>
                    </div>
                    {n.zadaci.length ? (
                      <ul>
                        {n.zadaci.map((z) => (
                          <li key={z.id}>
                            {z.ceka_dio ? '⏸ ' : z.u_radu ? '▶ ' : '• '}
                            <span className="meta">{z.kategorija}</span> {z.opis}
                            {z.ceka_dio && <b className="kr-cd"> {t('Karta.cekaDio')}</b>}
                            {z.radnici.length > 0 && <span className="meta"> · {z.radnici.join(', ')}</span>}
                          </li>
                        ))}
                      </ul>
                    ) : <p className="meta">{t('Karta.sviZadaciGotovi')}</p>}
                  </div>
                ))}
                {detalj.dijelovi.length > 0 && (
                  <div className="kr-dijelovi">
                    <b>🛒 {t('Karta.dijeloviCekaju')}</b>
                    <ul>{detalj.dijelovi.map((d) => <li key={d.id}>{String(d.kolicina).replace('.', ',')} {d.jmj} · {d.naziv} <span className="meta">({t('Karta.dio_' + d.status)})</span></li>)}</ul>
                  </div>
                )}
                {detalj.servis && (
                  <div className={'kr-servis kr-s-' + detalj.servis.status}>
                    🔧 {t('Karta.servis')}: <b>{t('Karta.servis_' + detalj.servis.status)}</b>
                    {detalj.servis.iduci_datum && <> · {t('Karta.servisDo', { datum: dmy(detalj.servis.iduci_datum) })}</>}
                    {detalj.servis.km_preostalo != null && <> · {t('Karta.servisKm', { km: Number(detalj.servis.km_preostalo).toLocaleString('hr-HR') })}</>}
                  </div>
                )}
              </>
            )}
          </div>
        )}
      </div>
    </Layout>
  )
}
