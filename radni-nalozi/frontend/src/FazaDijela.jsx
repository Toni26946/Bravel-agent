import { useT } from './i18n'

// Gdje je naručeni dio: Traženo → Naručeno → Stiglo → Ugrađeno → U Aprossu (Toni 02.12.2026.).
// `n` = narudžba s API-ja (/narudzbe): faza, trazeno/naruceno/stiglo/ugradjeno_kad, apross_broj.
const KORACI = ['trazeno', 'naruceno', 'stiglo', 'ugradjeno', 'apross']

const dan = (iso) => {
  if (!iso) return ''
  const d = new Date(iso)
  return `${String(d.getDate()).padStart(2, '0')}.${String(d.getMonth() + 1).padStart(2, '0')}.`
}

export default function FazaDijela({ n }) {
  const { t } = useT()
  const faza = n.faza || n.status || 'trazeno'
  const tren = Math.max(0, KORACI.indexOf(faza))
  const kad = { trazeno: n.trazeno, naruceno: n.naruceno, stiglo: n.stiglo, ugradjeno: n.ugradjeno_kad }
  return (
    <div className="faza-dijela" aria-label={t('Faza.naslov')}>
      {KORACI.map((k, i) => {
        const klasa = i < tren ? 'gotovo' : i === tren ? 'sada' : 'jos'
        const datum = k === 'apross' ? (n.apross_broj ? `#${n.apross_broj}` : '') : dan(kad[k])
        return (
          <span key={k} className={'fd-korak fd-' + klasa}>
            {i < tren || (i === tren && i === KORACI.length - 1) ? '✓ ' : ''}{t('Faza.' + k)}
            {i <= tren && datum ? <small> {datum}</small> : null}
          </span>
        )
      })}
    </div>
  )
}
