import { useEffect, useRef } from 'react'
import { useNavigate } from 'react-router-dom'
import Layout from '../Layout'
import { useT } from '../i18n'
import { temaZaOkvir } from '../tema'

// Stranice na koje gumbi iz plave trake Plana smiju voditi (poruka iz iframea).
const DOPUSTENE_STRANICE = ['/izbornik']
const NOVI_NALOG_ZA_PRIO = /^\/nalozi\/novi\?gb=[A-Za-z0-9%._-]+&prioritet=1$/

// „Plan radione" — vidljivo SAMO vlasniku (ai_poslovodja). Spojeno na stvarne
// naloge/operacije/mjerače. Iframe popunjava cijeli prostor sadržaja (bez rubova).
export default function Plan() {
  const nav = useNavigate()
  const { t, jezik } = useT()
  const makniTemu = useRef(null)
  useEffect(() => () => { if (makniTemu.current) makniTemu.current() }, [])

  // Klik na garažni broj u iframeu → poruka iz plan-demo.html → otvori cijeli nalog.
  useEffect(() => {
    const naPoruku = (e) => {
      if (e.origin !== window.location.origin) return
      const d = e.data
      if (d && d.tip === 'plan-otvori-nalog' && d.id != null) nav(`/nalozi/${d.id}`)
      // Gumb u plavoj traci Plana (npr. „Tekući radovi", WhatsApp #611) — samo dopuštene stranice.
      if (d && d.tip === 'plan-otvori-stranicu' && DOPUSTENE_STRANICE.includes(d.put)) nav(d.put)
      // Prioriteti: vozilo bez otvorenog naloga → obrazac „Novi nalog" s tim GB-om (WhatsApp #717).
      if (d && d.tip === 'plan-otvori-stranicu' && NOVI_NALOG_ZA_PRIO.test(d.put || '')) nav(d.put)
    }
    window.addEventListener('message', naPoruku)
    return () => window.removeEventListener('message', naPoruku)
  }, [nav])

  // Iframe sam skrola (ima svoju traku) — ugasi vanjski skrol .sadrzaj-a dok smo na
  // Planu, inače su DVIJE trake. Padding/maxWidth se tu ponište da iframe ide od
  // ruba do ruba i pune visine; po izlasku se vrati staro.
  useEffect(() => {
    const el = document.querySelector('.sadrzaj')
    if (!el) return
    const prev = { overflow: el.style.overflow, padding: el.style.padding, maxWidth: el.style.maxWidth }
    el.classList.add('puni-ekran')   // 📱 mobitel: ostavi mjesta donjoj navigaciji
    el.style.overflow = 'hidden'
    el.style.padding = '0'
    el.style.maxWidth = 'none'
    return () => { el.classList.remove('puni-ekran'); el.style.overflow = prev.overflow; el.style.padding = prev.padding; el.style.maxWidth = prev.maxWidth }
  }, [])

  return (
    <Layout naslov={t('Plan.naslov')}>
      <div style={{ height: '100%' }}>
        {/* Jezik ide u adresu — promjena jezika ponovo učita Plan na novom jeziku (09.12.2026.). */}
        <iframe
          key={jezik}
          src={`/plan-demo.html?jezik=${encodeURIComponent(jezik)}`}
          title={t('Plan.naslov')}
          onLoad={(e) => { if (makniTemu.current) makniTemu.current(); makniTemu.current = temaZaOkvir(e.currentTarget) }}
          style={{ width: '100%', height: '100%', border: 0, display: 'block', background: '#fff' }}
        />
      </div>
    </Layout>
  )
}
