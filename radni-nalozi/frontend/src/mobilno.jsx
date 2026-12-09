// Mobilni prikaz (Toni 09.12.2026.: „sadržaj prvi"). Na računalu (> 760 px) ove komponente samo
// iscrtaju svoju djecu kao i prije — ništa se ne mijenja. Na mobitelu:
//  - <MobFilteri>: filteri/pretraga skupljeni u jedan redak „🔍 Filteri ▾" (otvara se dodirom),
//  - <MobVise>: rjeđe akcije u izborniku „⋯ Više" (ploča odozdo),
//  - useMobitel(): je li uski ekran.
// Mehaničari (uloga „radnik") NE dobivaju mobilni raspored — Toni: „za mehaničare se ništa ne mijenja".
import { useEffect, useState } from 'react'
import { useT } from './i18n'
import { useAuth } from './auth'

export const MOB_UPIT = '(max-width: 760px)'

export function jeMobitel() {
  return typeof window !== 'undefined' && !!window.matchMedia && window.matchMedia(MOB_UPIT).matches
}

export function useMobitel() {
  const { korisnik } = useAuth()
  const [mob, setMob] = useState(jeMobitel)
  useEffect(() => {
    if (!window.matchMedia) return undefined
    const mq = window.matchMedia(MOB_UPIT)
    const f = () => setMob(mq.matches)
    f()
    mq.addEventListener ? mq.addEventListener('change', f) : mq.addListener(f)
    return () => { mq.removeEventListener ? mq.removeEventListener('change', f) : mq.removeListener(f) }
  }, [])
  return mob && korisnik?.uloga !== 'radnik'
}

// Filteri: na mobitelu skupljeni. `sazetak` = što je trenutno odabrano (npr. „Kamioni · Aktivno"),
// `aktivno` = je li išta osim zadanog uključeno (gumb se tada istakne).
export function MobFilteri({ children, sazetak = '', aktivno = false, naslov }) {
  const mob = useMobitel()
  const { t } = useT()
  const [otv, setOtv] = useState(false)
  if (!mob) return <>{children}</>
  return (
    <div className={'mob-filteri' + (otv ? ' otv' : '')}>
      <button type="button" className={'mob-filteri-gumb' + (aktivno ? ' akt' : '')}
        onClick={() => setOtv((o) => !o)} aria-expanded={otv}>
        <span className="mf-ik" aria-hidden="true">⚙️</span>
        <span className="mf-txt">{naslov || t('Mob.filteri')}</span>
        {sazetak && <span className="mf-saz">{sazetak}</span>}
        <span className="mf-str" aria-hidden="true">{otv ? '▴' : '▾'}</span>
      </button>
      {otv && <div className="mob-filteri-tijelo">{children}</div>}
    </div>
  )
}

// Rjeđe akcije: na računalu u retku kao i prije; na mobitelu gumb „⋯" otvara ploču odozdo.
// Dodir na bilo koju akciju u ploči zatvara ploču.
export function MobVise({ children, naslov, gumbTekst }) {
  const mob = useMobitel()
  const { t } = useT()
  const [otv, setOtv] = useState(false)
  useEffect(() => {
    if (!otv) return undefined
    const esc = (e) => { if (e.key === 'Escape') setOtv(false) }
    window.addEventListener('keydown', esc)
    return () => window.removeEventListener('keydown', esc)
  }, [otv])
  if (!mob) return <>{children}</>
  return (
    <>
      <button type="button" className="mob-vise-gumb" onClick={() => setOtv(true)}
        aria-haspopup="dialog" aria-label={naslov || t('Mob.vise')}>
        <span aria-hidden="true">⋯</span>{gumbTekst !== '' && <span className="mv-txt">{gumbTekst || t('Mob.vise')}</span>}
      </button>
      {otv && (
        <div className="mob-ploca-pozadina" onClick={() => setOtv(false)}>
          <div className="mob-ploca" role="dialog" aria-label={naslov || t('Mob.vise')}
            onClick={(e) => e.stopPropagation()}>
            <div className="mob-ploca-glava">
              <span>{naslov || t('Mob.vise')}</span>
              <button type="button" className="mob-ploca-x" onClick={() => setOtv(false)} aria-label={t('Mob.zatvori')}>✕</button>
            </div>
            <div className="mob-ploca-tijelo" onClickCapture={(e) => {
              // zatvori nakon akcije (gumb/poveznica), ali ne kod klika na prazno ili u polje za unos
              if (e.target.closest('button, a')) setTimeout(() => setOtv(false), 0)
            }}>
              {children}
            </div>
          </div>
        </div>
      )}
    </>
  )
}
