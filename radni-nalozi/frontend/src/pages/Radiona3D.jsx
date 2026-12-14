import { useEffect, useRef, useState } from 'react'
import Layout from '../Layout'
import { api } from '../api'
import { useT } from '../i18n'
import { Spinner } from '../ui'
import { temaZaOkvir } from '../tema'

// „3D radiona" — živi 3D prikaz hale iz kamera (Toni 07.12.2026.), radi i na mobitelu.
// Stranica (HTML) se dohvaća uz prijavu i stavlja u okvir (srcDoc → isti origin, pa sama
// dohvaća stanje mjesta i sličice kamera s /api/radiona3d istim tokenom). Stanje šalje
// računalo u uredu; kad je ugašeno, stranica pokaže zadnje poznato stanje s vremenom.
export default function Radiona3D() {
  const { t } = useT()
  const [html, setHtml] = useState(null)
  const [greska, setGreska] = useState('')
  const makniTemu = useRef(null)
  useEffect(() => () => { if (makniTemu.current) makniTemu.current() }, [])

  useEffect(() => {
    let ziv = true
    api.radiona3dStranica()
      .then((h) => { if (ziv) setHtml(h) })
      .catch((e) => { if (ziv) setGreska(e.message || t('api.greska', { status: '' })) })
    return () => { ziv = false }
  }, [])

  // Okvir sam skrola i ide od ruba do ruba (kao Plan radione) — ugasi vanjski skrol i rubove.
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
    <Layout naslov={t('tab.radiona3d')}>
      <div style={{ height: '100%' }}>
        {html ? (
          <iframe
            srcDoc={html}
            title={t('tab.radiona3d')}
            allow="fullscreen"
            onLoad={(e) => { if (makniTemu.current) makniTemu.current(); makniTemu.current = temaZaOkvir(e.currentTarget) }}
            style={{ width: '100%', height: '100%', border: 0, display: 'block', background: '#e9e7e1' }}
          />
        ) : greska ? (
          <p style={{ padding: 16 }} role="alert">{greska}</p>
        ) : (
          <div style={{ padding: 16 }}><Spinner /> {t('Radiona3D.ucitavam')}</div>
        )}
      </div>
    </Layout>
  )
}
