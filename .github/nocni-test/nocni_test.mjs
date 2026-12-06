// Noćni test Radnih naloga (06.12.2026.) — svaku noć prođe CIJELI živi portal na računalu
// i na mobitelu: svaka stranica, kartice/filteri, otvaranje naloga, vozila, zaduženja, prijave.
// SAMO ČITA: prijava GitHubovim OIDC tokenom daje račun „nocni-test" kojem server odbija
// svaki POST/PUT/PATCH/DELETE, a uz to i ovdje blokiramo svaki ne-GET zahtjev (dvostruko).
// Rezultat ide u Moj mozak (heartbeat /api/javi, sustav „rn-nocni-test").
import { chromium, devices } from 'playwright'
import fs from 'node:fs'

const BASE = (process.env.APP_URL || 'https://bravel-radni-nalozi.fly.dev').replace(/\/$/, '')
const MOZAK = 'https://moj-mozak.fly.dev/api/javi'
const SIGURNE = new Set(['GET', 'HEAD', 'OPTIONS'])
fs.mkdirSync('shots', { recursive: true })

// [putanja, naziv] — popis se dopunjuje i svim poveznicama iz izbornika (nova kartica = sama u testu).
const STRANICE = [
  ['/nalozi', 'Nalozi'], ['/nalozi/novi', 'Novi nalog'], ['/plan', 'Plan radione'],
  ['/izbornik', 'Tekući radovi'], ['/vozila-u-radu', 'Vozila u radu'], ['/izasli', 'Izašli iz radione'],
  ['/testovi-kocnica', 'Testovi kočnica'], ['/vozila', 'Popis vozila'], ['/sifrarnik', 'Šifrarnik (registar)'],
  ['/prikljucna', 'Priključna vozila'], ['/prikapcanje', 'Dnevnik prikapčanja'], ['/servisi', 'Servisi'],
  ['/parkiranje', 'Parkiranje'], ['/skladiste', 'Skladište'], ['/skladiste/primke', 'Primke'],
  ['/skladiste/izdatnice', 'Izdatnice'], ['/skladiste/narudzbe', 'Nabava dijelova'],
  ['/skladiste/dashboard', 'Evidencija dijelova'], ['/skladiste/inventura', 'Inventura'],
  ['/zaduzenja', 'Zaduženja'], ['/zaduzenja/novo', 'Novo zaduženje'], ['/slobodni-vozaci', 'Slobodni vozači'],
  ['/alat-radnika', 'Alat radnika'], ['/radnici', 'Radnici'], ['/pregledi', 'Pregledi'], ['/steta', 'Šteta'],
  ['/vozaci', 'Vozači'], ['/prijave', 'Prijave kvarova'], ['/prijave/nova', 'Nova prijava'],
  ['/moja-radiona', 'Moja radiona'], ['/moj-ucinak', 'Moj učinak'], ['/evidencija', 'Radno vrijeme'],
  ['/imenik', 'Imenik'], ['/profil', 'Profil'], ['/valjci', 'Valjci'],
]
// Klikovi: lista → prvi redak → detalj (→ vozilo iz naloga).
const KLIKOVI = [
  { lista: '/nalozi', sel: '.karta.klik', cilj: /^\/nalozi\/\d+$/, naziv: 'Otvori nalog', dalje: { sel: '.veza-vozilo', cilj: /^\/vozila\/\d+$/, naziv: 'Nalog → vozilo' } },
  { lista: '/zaduzenja', sel: '.klik-red, .karta.klik', cilj: /^\/zaduzenja\/\d+$/, naziv: 'Otvori zaduženje' },
  { lista: '/prijave', sel: '.karta.klik', cilj: /^\/prijave\/\d+$/, naziv: 'Otvori prijavu' },
]

const kratko = (u) => u.replace(BASE, '').split('?')[0].replace(/\/\d+/g, '/:id').slice(0, 60)

async function githubToken() {
  const url = process.env.ACTIONS_ID_TOKEN_REQUEST_URL, tok = process.env.ACTIONS_ID_TOKEN_REQUEST_TOKEN
  if (!url || !tok) throw new Error('nema GitHub OIDC (permissions: id-token: write)')
  const r = await fetch(url + '&audience=bravel-radni-nalozi', { headers: { Authorization: 'bearer ' + tok } })
  const j = await r.json()
  if (!j.value) throw new Error('GitHub OIDC ' + r.status)
  return j.value
}

async function prijava() {
  const r = await fetch(BASE + '/api/auth/nocni-test', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ token: await githubToken() }),
  })
  const j = await r.json().catch(() => ({}))
  if (!j.access_token) throw new Error(`prijava ${r.status}: ${JSON.stringify(j).slice(0, 150)}`)
  return j.access_token
}

async function javiMozgu(status, poruka) {
  const t = process.env.MOZAK_JAVI_TOKEN
  if (!t) { console.log('::warning::MOZAK_JAVI_TOKEN nije postavljen — mozak ne zna rezultat'); return }
  try {
    const r = await fetch(MOZAK, {
      method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Mozak-Token': t },
      body: JSON.stringify({ sustav: 'rn-nocni-test', naziv: 'RN noćni test portala', status, poruka: poruka.slice(0, 500), interval_min: 1800 }),
    })
    console.log('Mozak:', r.status)
  } catch (e) { console.log('::warning::Mozak nedostupan: ' + e.message) }
}

// Jedan „uređaj" (računalo ili mobitel): vlastiti kontekst, sve stranice redom.
async function uredjaj(b, ime, opcije, token) {
  const ctx = await b.newContext({ ...opcije, locale: 'hr-HR', timezoneId: 'Europe/Zagreb' })
  await ctx.addInitScript((t) => { try { localStorage.setItem('token', t); localStorage.setItem('nav_otvoren', '0') } catch (e) { /* */ } }, token)
  const blokirano = []
  await ctx.route('**/*', (r) => {
    const m = r.request().method()
    if (SIGURNE.has(m)) return r.continue()
    blokirano.push(`${m} ${kratko(r.request().url())}`)
    return r.abort('blockedbyclient')
  })
  const page = await ctx.newPage()
  page.on('dialog', (d) => d.dismiss().catch(() => {}))   // potvrde („Obriši?") uvijek ODUSTANI
  let tren = null   // {greske, upoz} stranice koja se upravo provjerava
  page.on('pageerror', (e) => tren && tren.greske.push('JS greška: ' + String(e.message).slice(0, 100)))
  page.on('response', (r) => {
    if (!tren || !r.url().startsWith(BASE + '/api/')) return
    const s = r.status()
    if (s >= 500) tren.greske.push(`server ${s} ${kratko(r.url())}`)
    else if (s >= 400) tren.upoz.push(`${s} ${kratko(r.url())}`)
  })
  const rez = []

  async function pregledaj(naziv, put, radnja) {
    tren = { greske: [], upoz: [] }
    const t0 = Date.now()
    try {
      await radnja()
      await page.waitForLoadState('networkidle', { timeout: 12000 }).catch(() => {})
      await page.waitForTimeout(500)
      if (await page.locator('.spinner').count()) {
        await page.waitForTimeout(4000)
        if (await page.locator('.spinner').count()) tren.upoz.push('i dalje se učitava')
      }
      const sad = new URL(page.url()).pathname
      if (put instanceof RegExp ? !put.test(sad) : sad !== put) tren.greske.push('završilo na ' + sad)
      const tekst = (await page.locator('body').innerText().catch(() => '')).trim()
      if (tekst.length < 20) tren.greske.push('prazna stranica')
      // Crvene poruke greške (ne sadržaj: „⚠ Fali (1): …" u zaduženju je popis stavki, ne kvar).
      for (const g of (await page.locator('.greska').allInnerTexts().catch(() => [])).slice(0, 2)) {
        if (g.trim() && !/^⚠\s*Fali/.test(g.trim())) tren.upoz.push('poruka: ' + g.trim().slice(0, 80))
      }
      const sirina = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
      if (opcije.isMobile && sirina > 4) tren.upoz.push(`širi od ekrana (+${sirina}px)`)
      // Kartice/filteri na stranici (samo prikaz — izmjene ionako ne prolaze)
      const chipovi = page.locator('main .chip:visible')
      const n = Math.min(await chipovi.count(), 6)
      for (let i = 0; i < n; i++) {
        await chipovi.nth(i).click({ timeout: 3000 }).catch(() => {})
        await page.waitForTimeout(250)
      }
    } catch (e) {
      tren.greske.push(String(e.message).split('\n')[0].slice(0, 100))
    }
    const r = { naziv, put: String(put), ms: Date.now() - t0, ...tren }
    if (r.greske.length) await page.screenshot({ path: `shots/${ime}-${naziv.replace(/[^\w]+/g, '_')}.png`, fullPage: true }).catch(() => {})
    rez.push(r)
    tren = null
    return r
  }

  // 1) Izbornik: otvori, raširi grupe, pokupi sve poveznice.
  await pregledaj('Izbornik', '/nalozi', async () => {
    await page.goto(BASE + '/nalozi', { waitUntil: 'domcontentloaded', timeout: 30000 })
    await page.locator('.nav-toggle').waitFor({ timeout: 15000 })
    if (!(await page.locator('.tabbar a[href]').first().isVisible())) await page.locator('.nav-toggle').click({ timeout: 5000 })
    await page.waitForTimeout(400)
    for (const g of await page.locator('.nav-grupa:not(.otv) .nav-grupa-glava').all()) await g.click({ timeout: 3000 }).catch(() => {})
    if (!(await page.locator('.tabbar a[href]').first().isVisible())) tren.greske.push('izbornik se ne otvara')
    const n = await page.locator('.tabbar a[href]').count()
    if (n < 10) tren.greske.push(`izbornik ima samo ${n} poveznica`)
  })
  const izIzbornika = await page.locator('.tabbar a[href]').evaluateAll((as) => as.map((a) => a.getAttribute('href')))
  const popis = [...STRANICE]
  for (const h of izIzbornika) if (h && h.startsWith('/') && !popis.some(([p]) => p === h)) popis.push([h, 'Izbornik ' + h])

  // 2) Svaka stranica.
  for (const [put, naziv] of popis) {
    await pregledaj(naziv, put, () => page.goto(BASE + put, { waitUntil: 'domcontentloaded', timeout: 30000 }))
  }

  // 3) Klikovi lista → detalj.
  for (const k of KLIKOVI) {
    await page.goto(BASE + k.lista, { waitUntil: 'domcontentloaded', timeout: 30000 }).catch(() => {})
    await page.waitForLoadState('networkidle', { timeout: 12000 }).catch(() => {})
    const prvi = page.locator(k.sel.split(',').map((s) => s.trim() + ':visible').join(', ')).first()
    // Prazan popis (npr. nema otvorenih prijava) nije kvar — samo se nema što otvoriti.
    if (!(await prvi.count())) { rez.push({ naziv: k.naziv + ' (popis prazan)', put: k.lista, greske: [], upoz: [] }); continue }
    await pregledaj(k.naziv, k.cilj, () => prvi.click({ timeout: 8000 }))
    if (k.dalje && (await page.locator(k.dalje.sel).count())) {
      await pregledaj(k.dalje.naziv, k.dalje.cilj, () => page.locator(k.dalje.sel).first().click({ timeout: 8000 }))
    }
  }
  await ctx.close()
  return { ime, rez, blokirano }
}

let status = 'greska', poruka = ''
try {
  const token = await prijava()
  const b = await chromium.launch()
  const [rac, mob] = await Promise.all([
    uredjaj(b, 'Računalo', { viewport: { width: 1366, height: 900 } }, token),
    uredjaj(b, 'Mobitel', { ...devices['Pixel 7'] }, token),
  ])
  await b.close()

  const dijelovi = [], detalji = []
  let ukupnoGr = 0, ukupnoUp = 0
  const md = ['| Uređaj | Stranica | Rezultat | ms |', '|---|---|---|---|']
  for (const u of [rac, mob]) {
    const lose = u.rez.filter((r) => r.greske.length)
    const up = u.rez.filter((r) => !r.greske.length && r.upoz.length)
    ukupnoGr += lose.length; ukupnoUp += up.length
    dijelovi.push(`${lose.length ? '❌' : '✅'} ${u.ime} ${u.rez.length - lose.length}/${u.rez.length}`)
    for (const r of lose) detalji.push(`❌ ${u.ime[0]} ${r.naziv}: ${r.greske[0]}`)
    for (const r of up) detalji.push(`⚠️ ${u.ime[0]} ${r.naziv}: ${r.upoz[0]}`)
    for (const r of u.rez) {
      const ozn = r.greske.length ? '❌ ' + r.greske.join('; ') : r.upoz.length ? '⚠️ ' + r.upoz.join('; ') : '✅'
      md.push(`| ${u.ime} | ${r.naziv} (${r.put}) | ${ozn.replace(/\|/g, '/')} | ${r.ms ?? ''} |`)
      console.log(`${u.ime.padEnd(8)} ${ozn.slice(0, 2)} ${r.naziv} ${r.greske.concat(r.upoz).join('; ')}`)
    }
    const bl = [...new Set(u.blokirano)]
    if (bl.length) md.push(`| ${u.ime} | blokirana spremanja (namjerno) | ${bl.slice(0, 15).join(', ')} | |`)
  }
  status = ukupnoGr ? 'greska' : ukupnoUp ? 'upozorenje' : 'ok'
  poruka = dijelovi.join(' · ') + (detalji.length ? ' — ' + detalji.join(' · ') : '')
  if (process.env.GITHUB_STEP_SUMMARY) fs.appendFileSync(process.env.GITHUB_STEP_SUMMARY, `## RN noćni test\n\n${poruka}\n\n${md.join('\n')}\n`)
} catch (e) {
  poruka = '❌ Test se nije mogao provesti: ' + String(e.message).slice(0, 300)
}
console.log(status, poruka)
await javiMozgu(status, poruka)
process.exit(status === 'greska' ? 1 : 0)
