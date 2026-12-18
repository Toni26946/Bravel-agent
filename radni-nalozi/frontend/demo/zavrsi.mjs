// Završni korak DEMO builda (npm run build:demo): neutralne ikone i logo, zamjene teksta u
// datotekama iz public/ (kopiraju se bez obrade) i PROVJERA da u dist/ nigdje nema „bravel".
// Ako ima — build pada (demo se ne smije objaviti s pravim nazivom).
import { cpSync, existsSync, readdirSync, readFileSync, rmSync, statSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { fileURLToPath } from 'node:url'
import { zamijeni, ZABRANJENO_SUMA, ZABRANJENO_INTERNO, ZABRANJENO_MARKA } from './zamjene.mjs'

const DEMO = fileURLToPath(new URL('.', import.meta.url))
const DIST = join(DEMO, '..', 'dist')

cpSync(join(DEMO, 'demo-logo.svg'), join(DIST, 'demo-logo.svg'))
cpSync(join(DEMO, 'icons'), join(DIST, 'icons'), { recursive: true })
// (precache u sw.js nakon zamjene traži demo-logo.svg umjesto Bravelovog loga)
if (existsSync(join(DIST, 'bravel-logo.png'))) rmSync(join(DIST, 'bravel-logo.png'))

const TEKST = /\.(html|js|mjs|css|json|webmanifest|txt|svg)$/i
const nadeno = []
function prodji(dir) {
  for (const ime of readdirSync(dir)) {
    const put = join(dir, ime)
    if (statSync(put).isDirectory()) { prodji(put); continue }
    if (!TEKST.test(ime)) continue
    const staro = readFileSync(put, 'utf8')
    const novo = zamijeni(staro)
    if (novo !== staro) writeFileSync(put, novo)
    if (/bravel/i.test(novo)) nadeno.push(put.slice(DIST.length + 1))
    const s = ZABRANJENO_SUMA.exec(novo)
    if (s) nadeno.push(`${put.slice(DIST.length + 1)} (šumarstvo: „${novo.slice(Math.max(0, s.index - 30), s.index + 30)}")`)
    const i = ZABRANJENO_INTERNO.exec(novo)
    if (i) nadeno.push(`${put.slice(DIST.length + 1)} (interni sustav: „${novo.slice(Math.max(0, i.index - 30), i.index + 30)}")`)
    const m = ZABRANJENO_MARKA.exec(novo)
    if (m) nadeno.push(`${put.slice(DIST.length + 1)} (marka guma: „${novo.slice(Math.max(0, m.index - 30), m.index + 30)}")`)
  }
}
prodji(DIST)
if (nadeno.length) {
  console.error('DEMO build: „bravel" je još u:', nadeno)
  process.exit(1)
}
console.log('DEMO build: bez naziva „Bravel" ✔')
