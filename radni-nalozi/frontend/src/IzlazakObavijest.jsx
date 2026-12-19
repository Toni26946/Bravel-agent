// 🚚 „VOZILO JE NAPUSTILO RADIONU" — skočni prozor (WhatsApp #1017, Veljko 19.12.2026.).
// Kad vozilo izađe iz radione dok je nalog još u radu, server zapiše obavijest za svakoga tko je
// ZADNJI radio na nekoj operaciji tog naloga. Ovdje mu ona iskoči pri sljedećem otvaranju
// aplikacije (dok je ne zatvori, i samo dok je nalog još u radu). Ništa se ne mijenja samo:
// „Otvori nalog" vodi na nalog, „U redu" samo zatvara prozor.
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { api } from './api'
import { useT } from './i18n'

const RAZMAK_MS = 5 * 60 * 1000   // Layout se remontira na svakoj stranici — ne pitaj server svaki put
let zadnjaProvjera = 0

const udalj = (m) => (m == null ? '?' : m >= 1000 ? `${(m / 1000).toFixed(1).replace('.', ',')} km` : `${Math.round(m)} m`)

export default function IzlazakObavijest() {
  const { t } = useT()
  const idi = useNavigate()
  const [lista, setLista] = useState([])
  const [radi, setRadi] = useState(false)

  useEffect(() => {
    if (Date.now() - zadnjaProvjera < RAZMAK_MS) return undefined
    zadnjaProvjera = Date.now()
    let ziv = true
    api.izlazakObavijesti().then((r) => { if (ziv) setLista(r.obavijesti || []) }).catch(() => {})
    return () => { ziv = false }
  }, [])

  const o = lista[0]
  if (!o) return null

  const zatvori = async (naNalog) => {
    setRadi(true)
    try { await api.izlazakZatvori(o.id) } catch { /* prozor se svejedno makne */ }
    setRadi(false)
    setLista((x) => x.slice(1))
    if (naNalog && o.nalog_id) idi(`/nalozi/${o.nalog_id}`)
  }

  return (
    <div className="modal-pokrov no-print" role="dialog" aria-modal="true" aria-label={t('izlazak.naslov')}>
      <div className="modal-kutija">
        <h3 style={{ marginTop: 0 }}>{t('izlazak.naslov')}</h3>
        <p>{t('izlazak.tekst', { gb: o.gb || '?', broj: o.broj || '', d: udalj(o.udaljenost_m) })}</p>
        {o.operacije?.length > 0 && <p><strong>{t('izlazak.operacije', { ops: o.operacije.join(', ') })}</strong></p>}
        <p>{t('izlazak.pitanje')}</p>
        <div className="btn-red">
          <button type="button" className="btn sekund" disabled={radi} onClick={() => zatvori(false)}>{t('izlazak.uRedu')}</button>
          <button type="button" className="btn" disabled={radi} onClick={() => zatvori(true)}>{t('izlazak.otvori')}</button>
        </div>
      </div>
    </div>
  )
}
