import { useT } from './i18n'
import { hrDatum } from './pregledi'

// 🛞 Michelin ugovor za gume (po GB-u; od 08.12.2026. vodi se u RN-u, Vozila → Michelin ugovor). m = {ugovor: bool|null, broj, od, do}.
// Bez zapisa (ili ugovor null) ne prikazuje ništa — osobni auti i prodana vozila nisu označeni.
export default function MichelinOznaka({ m, veliko = false }) {
  const { t } = useT()
  if (!m || m.ugovor == null) return null
  const da = !!m.ugovor
  const dodatak = da && (m.broj || m.do)
    ? ' · ' + [m.broj ? `${t('mich.broj')} ${m.broj}` : '', m.do ? `${t('mich.do')} ${hrDatum(m.do)}` : '']
      .filter(Boolean).join(' · ')
    : ''
  const stil = {
    display: 'inline-block', borderRadius: 6, fontWeight: 700, whiteSpace: 'nowrap',
    padding: veliko ? '3px 8px' : '1px 6px', fontSize: veliko ? 13 : 11,
    background: da ? '#1d4ed8' : 'transparent', color: da ? '#fff' : '#9ca3af',
    border: da ? '1px solid #1d4ed8' : '1px dashed #9ca3af',
  }
  return (
    <span style={stil} title={da ? t('mich.naslov') : t('mich.naslovNe')}>
      🛞 {da ? t('mich.da') : t('mich.ne')}{dodatak}
    </span>
  )
}
