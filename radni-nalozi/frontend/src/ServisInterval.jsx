import { useState } from 'react'
import { api } from './api'
import { useT } from './i18n'

// ⚙️ Servisni interval kamiona (km + mjeseci) — isti API kao na ekranu Servisi (#671),
// ali dostupan i iz (starog) radnog naloga, uz servisni banner (WhatsApp #674, Veljko).
// s = servisni status iz /vozila/servisi/vozilo/{gb}; onSpremljeno = ponovno učitaj status.
export default function ServisInterval({ gb, s, onSpremljeno }) {
  const { t } = useT()
  const [otv, setOtv] = useState(false)
  const [kmVal, setKmVal] = useState('')
  const [mjVal, setMjVal] = useState('')
  const [greska, setGreska] = useState('')
  const [radi, setRadi] = useState(false)

  const kmBroj = (x) => { try { return Math.round(x).toLocaleString('hr-HR') } catch (_) { return x } }

  const otvori = (e) => {
    if (e) e.stopPropagation()
    setKmVal(String(s?.prag_km || '')); setMjVal(String(s?.int_mj || 12)); setGreska(''); setOtv(true)
  }

  const spremi = async () => {
    const km = parseInt(String(kmVal).replace(/[.\s]/g, ''), 10)
    const mj = parseInt(mjVal, 10)
    if (!(km >= 1000 && km <= 500000) || !(mj >= 1 && mj <= 60)) { setGreska(t('servisi.intGreska')); return }
    setRadi(true)
    try { await api.servisiUredi(gb, { servis_prag_km: km, servis_int_mj: mj }); setOtv(false); onSpremljeno && onSpremljeno() }
    catch (e) { setGreska(e.message || t('servisi.intGreska')) } finally { setRadi(false) }
  }

  if (!otv) {
    return (
      <div className="si-red">
        <span className="meta">{t('servisi.prag')}: {kmBroj(s?.prag_km || 0)} km / {s?.int_mj || 12} {t('servisi.mj')}</span>
        <button type="button" className="btn sekund mali" style={{ flex: '0 0 auto' }} onClick={otvori}>⚙️ {t('servisi.interval')}</button>
      </div>
    )
  }
  return (
    <div className="btn-red" style={{ marginTop: 8, flexWrap: 'wrap', alignItems: 'flex-end' }}>
      <label className="meta" style={{ display: 'flex', flexDirection: 'column' }}>
        {t('servisi.intKm')}
        <input type="number" inputMode="numeric" min="1000" max="500000" step="1000" className="pretraga-input"
          style={{ maxWidth: 130, marginBottom: 0 }} value={kmVal} onChange={(e) => setKmVal(e.target.value)} />
      </label>
      <label className="meta" style={{ display: 'flex', flexDirection: 'column' }}>
        {t('servisi.intMj')}
        <input type="number" inputMode="numeric" min="1" max="60" className="pretraga-input"
          style={{ maxWidth: 80, marginBottom: 0 }} value={mjVal} onChange={(e) => setMjVal(e.target.value)} />
      </label>
      <button type="button" className="btn mali" style={{ flex: '0 0 auto' }} disabled={radi} onClick={spremi}>{radi ? '…' : t('common.spremi')}</button>
      <button type="button" className="btn sekund mali" style={{ flex: '0 0 auto' }} onClick={() => setOtv(false)}>{t('common.odustani')}</button>
      {greska && <div className="greska" style={{ width: '100%' }}>{greska}</div>}
    </div>
  )
}
