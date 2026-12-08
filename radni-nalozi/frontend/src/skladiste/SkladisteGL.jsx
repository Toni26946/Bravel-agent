import { useEffect, useRef } from 'react'
import * as THREE from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'

// 3D prikaz skladišta (prostorija „ured + spremište" 4,60 × 12,34 m).
// x = od zapadnog zida (hodnik), z = od sjevernog zida (ured). Polica P1 = najviša (broji se odozgo).
// Regale i police upisuje skladištar (Skladište → Inventura); ovdje se samo crtaju.
const ROT = { E: -Math.PI / 2, W: Math.PI / 2, N: Math.PI, S: 0 }   // prednja strana = lokalno -z

function kutija(w, h, d, boja, opac) {
  const m = new THREE.MeshStandardMaterial({ color: boja, roughness: 0.85, transparent: opac !== undefined, opacity: opac ?? 1 })
  return new THREE.Mesh(new THREE.BoxGeometry(w, h, d), m)
}

function natpis(tekst, boja = '#ffd9b0', vel = 0.028) {
  const c = document.createElement('canvas'), g = c.getContext('2d'), fs = 56
  g.font = `700 ${fs}px Inter, Segoe UI, sans-serif`
  const w = Math.ceil(g.measureText(tekst).width) + 24
  c.width = w; c.height = fs + 20
  g.font = `700 ${fs}px Inter, Segoe UI, sans-serif`
  g.fillStyle = 'rgba(20,24,28,.8)'; g.beginPath()
  if (g.roundRect) g.roundRect(0, 0, w, c.height, 14); else g.rect(0, 0, w, c.height)
  g.fill(); g.fillStyle = boja; g.textBaseline = 'middle'; g.fillText(tekst, 12, c.height / 2 + 2)
  const s = new THREE.Sprite(new THREE.SpriteMaterial({ map: new THREE.CanvasTexture(c), depthTest: false, sizeAttenuation: false }))
  s.scale.set(vel * w / c.height, vel, 1); s.renderOrder = 10
  return s
}

function ocisti(o) {
  o.traverse((x) => {
    if (x.geometry) x.geometry.dispose()
    if (x.material) { if (x.material.map) x.material.map.dispose(); x.material.dispose() }
  })
}

// `uredi` = id regala koji se uređuje (način „Regali i police"): taj se regal mišem ili prstom
// vuče po podu, a na kraju povlačenja javlja se `onPomakni(id, x, z)`. Povlačenje izvan njega okreće pogled.
// `izvor` = {regal_id, polica} police s koje se artikl seli (narančasti okvir dok se bira nova polica).
export default function SkladisteGL({ soba, regali, brojPoMjestu, odabrano, nacin, onOdaberi, pogled, uredi, onPomakni, izvor }) {
  const mountRef = useRef(null)
  const ref = useRef({})
  const onRef = useRef(onOdaberi)
  onRef.current = onOdaberi
  const onPomRef = useRef(onPomakni)
  onPomRef.current = onPomakni
  ref.current.urediId = uredi ?? null

  // Scena, kamera, kontrole — jednom.
  useEffect(() => {
    const mount = mountRef.current
    const scene = new THREE.Scene()
    const cam = new THREE.PerspectiveCamera(45, 1, 0.05, 100)
    const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true })
    renderer.setPixelRatio(Math.min(2, window.devicePixelRatio || 1))
    mount.appendChild(renderer.domElement)
    renderer.domElement.style.touchAction = 'none'
    const controls = new OrbitControls(cam, renderer.domElement)
    controls.enableDamping = true; controls.maxPolarAngle = Math.PI * 0.49
    controls.minDistance = 1.2; controls.maxDistance = 24
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f96, 0.9))
    const sunce = new THREE.DirectionalLight(0xffffff, 0.55); sunce.position.set(3, 10, -2); scene.add(sunce)

    const W = soba.w, D = soba.d, CX = W / 2, CZ = D / 2
    const pod = kutija(W, 0.05, D, 0xcfd2cc); pod.position.set(CX, -0.025, CZ); scene.add(pod)
    const zid = (x0, z0, x1, z1) => {
      const m = kutija(Math.max(0.1, Math.abs(x1 - x0)), 1.1, Math.max(0.1, Math.abs(z1 - z0)), 0xf2ede4)
      m.position.set((x0 + x1) / 2, 0.55, (z0 + z1) / 2); scene.add(m)
    }
    zid(0, D, W, D); zid(0, 0, W, 0); zid(0, 0, 0, 4.3); zid(0, 5.3, 0, D); zid(W, 0, W, 4.3); zid(W, 5.3, W, D)
    const n1 = natpis('Hodnik', '#cfe8ff', 0.024); n1.position.set(-0.35, 0.4, 4.8); scene.add(n1)
    const n2 = natpis('Servis kamiona', '#cfe8ff', 0.024); n2.position.set(W + 0.35, 0.4, 4.8); scene.add(n2)
    const n3 = natpis('URED', '#cfe8ff', 0.024); n3.position.set(CX, 0.4, 2.5); scene.add(n3)

    const isticanje = kutija(1, 1, 1, 0x1aa3ff, 0.45)
    isticanje.material.depthWrite = false; isticanje.material.emissive = new THREE.Color(0x0a5fd0)
    isticanje.visible = false; isticanje.renderOrder = 5; scene.add(isticanje)
    const okvir = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
      new THREE.LineBasicMaterial({ color: 0x0077ff, depthTest: false }))
    okvir.visible = false; okvir.renderOrder = 6; scene.add(okvir)
    // narančasti okvir = polica s koje se artikl seli (dok se bira nova)
    const okvirIzvor = new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)),
      new THREE.LineBasicMaterial({ color: 0xff7a00, depthTest: false }))
    okvirIzvor.visible = false; okvirIzvor.renderOrder = 6; scene.add(okvirIzvor)

    const pocetni = () => {
      const f = cam.aspect < 0.75 ? 1.6 : cam.aspect < 1 ? 1.25 : 1
      controls.target.set(CX, 0.4, 8.6)
      cam.position.set(CX + 5 * f, 7.5 * f, 8.6 - 6.5 * f)
    }
    const ray = new THREE.Raycaster()
    const platno = renderer.domElement
    const zraka = (e) => {
      const b = platno.getBoundingClientRect()
      ray.setFromCamera(new THREE.Vector2((e.clientX - b.left) / b.width * 2 - 1, -(e.clientY - b.top) / b.height * 2 + 1), cam)
    }
    // --- povlačenje regala koji se uređuje (miš ili prst) ---
    const ravnina = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0), tocka = new THREE.Vector3()
    const uSobi = (v, pola, max) => {
      const k = Math.round(v * 20) / 20   // korak 5 cm
      return pola * 2 >= max ? Math.min(max, Math.max(0, k)) : Math.min(max - pola, Math.max(pola, k))
    }
    const metaUredi = () => {
      const s = ref.current
      return s.urediId != null && s.mjesta ? s.mjesta[`${s.urediId}:0`] : null
    }
    let dolje = null, vuci = null
    const naDown = (e) => {
      dolje = { x: e.clientX, y: e.clientY }
      const m = metaUredi()
      if (!m || vuci || e.button > 0) return
      zraka(e)
      const hit = ray.intersectObject(m, false)[0]
      if (!hit) return
      // ravnina kroz točku hvata → regal ostaje „zalijepljen" za prst/miš
      ravnina.constant = -hit.point.y
      const g = m.parent, p = m.geometry.parameters, bocno = Math.abs(Math.sin(g.rotation.y)) > 0.5
      vuci = {
        id: ref.current.urediId, g, pid: e.pointerId, pomak: false,
        x0: g.position.x, z0: g.position.z, dx: g.position.x - hit.point.x, dz: g.position.z - hit.point.z,
        hx: (bocno ? p.depth - 0.04 : p.width) / 2, hz: (bocno ? p.width : p.depth - 0.04) / 2,
      }
      controls.enabled = false   // ovaj slušač ide prije OrbitControls (capture) → pogled se ne okreće
      try { platno.setPointerCapture(e.pointerId) } catch { /* nije bitno */ }
    }
    const naMove = (e) => {
      if (vuci) {
        if (e.pointerId !== vuci.pid) return
        if (!vuci.pomak && Math.hypot(e.clientX - dolje.x, e.clientY - dolje.y) < 6) return
        vuci.pomak = true; platno.style.cursor = 'grabbing'
        zraka(e)
        if (!ray.ray.intersectPlane(ravnina, tocka)) return
        vuci.g.position.x = uSobi(tocka.x + vuci.dx, vuci.hx, W)
        vuci.g.position.z = uSobi(tocka.z + vuci.dz, vuci.hz, D)
        ref.current.osvjeziIsticanje?.()
        return
      }
      if (e.pointerType !== 'mouse') return
      const m = metaUredi()
      let nad = false
      if (m) { zraka(e); nad = ray.intersectObject(m, false).length > 0 }
      platno.style.cursor = nad ? 'grab' : ''
    }
    const pustiVuci = (e, vrati) => {
      const v = vuci
      vuci = null; controls.enabled = true; platno.style.cursor = ''
      try { platno.releasePointerCapture(e.pointerId) } catch { /* nije bitno */ }
      if (vrati) { v.g.position.x = v.x0; v.g.position.z = v.z0; ref.current.osvjeziIsticanje?.() }
      return v
    }
    const naUp = (e) => {
      if (vuci && e.pointerId === vuci.pid) {
        const v = pustiVuci(e, false)
        if (v.pomak) { dolje = null; onPomRef.current?.(v.id, v.g.position.x, v.g.position.z); return }
      }
      if (!dolje || Math.hypot(e.clientX - dolje.x, e.clientY - dolje.y) > 7) { dolje = null; return }
      dolje = null
      zraka(e)
      const hit = ray.intersectObjects(ref.current.mete || [], false)[0]
      if (hit) onRef.current?.(hit.object.userData)
    }
    const naCancel = (e) => { if (vuci && e.pointerId === vuci.pid) pustiVuci(e, true); dolje = null }
    platno.addEventListener('pointerdown', naDown, true)
    platno.addEventListener('pointermove', naMove)
    platno.addEventListener('pointerup', naUp)
    platno.addEventListener('pointercancel', naCancel)

    let prvi = true
    const resize = () => {
      const w = mount.clientWidth, h = mount.clientHeight
      if (!w || !h) return
      renderer.setSize(w, h, false); cam.aspect = w / h; cam.updateProjectionMatrix()
      if (prvi) { pocetni(); prvi = false }
    }
    resize()
    const ro = new ResizeObserver(resize); ro.observe(mount)
    let raf = 0, let_ = null
    const sat = new THREE.Clock()
    const tick = () => {
      const dt = sat.getDelta()
      if (let_) {
        let_.t = Math.min(1, let_.t + dt / 0.8); const k = 1 - Math.pow(1 - let_.t, 3)
        cam.position.lerpVectors(let_.od, let_.do_, k); controls.target.lerpVectors(let_.tOd, let_.tDo, k)
        if (let_.t >= 1) let_ = null
      }
      if (isticanje.visible) isticanje.material.opacity = 0.4 + 0.2 * Math.sin(performance.now() / 250)
      controls.update(); renderer.render(scene, cam); raf = requestAnimationFrame(tick)
    }
    tick()
    const leti = (poz, cilj) => { let_ = { od: cam.position.clone(), do_: poz, tOd: controls.target.clone(), tDo: cilj, t: 0 } }
    ref.current = {
      scene, cam, controls, isticanje, okvir, okvirIzvor, leti, mete: [],
      // tlocrt: cijela prostorija stane u platno (i na širokom ekranu), s mjestom za alat na dnu
      odozgo: () => {
        const tg = Math.tan(THREE.MathUtils.degToRad(cam.fov / 2))
        const h = Math.min(23.5, Math.max((D + 3.4) / (2 * tg), (W + 1.5) / (2 * tg * cam.aspect)))
        leti(new THREE.Vector3(CX, h, CZ + 0.31), new THREE.Vector3(CX, 0, CZ + 0.3))
      },
      pocetno: () => { const o = cam.position.clone(), t = controls.target.clone(); pocetni(); const p = cam.position.clone(), c = controls.target.clone(); cam.position.copy(o); controls.target.copy(t); leti(p, c) },
    }
    return () => {
      cancelAnimationFrame(raf); ro.disconnect()
      platno.removeEventListener('pointerdown', naDown, true)
      platno.removeEventListener('pointermove', naMove)
      platno.removeEventListener('pointerup', naUp)
      platno.removeEventListener('pointercancel', naCancel)
      controls.dispose(); ocisti(scene); renderer.dispose()
      if (renderer.domElement.parentNode) renderer.domElement.parentNode.removeChild(renderer.domElement)
    }
  }, [soba.w, soba.d])

  // Regali (crtaju se iznova kad se promijene podaci).
  useEffect(() => {
    const s = ref.current
    if (!s.scene) return
    if (s.grupa) { s.scene.remove(s.grupa); ocisti(s.grupa) }
    const grupa = new THREE.Group(); s.grupa = grupa; s.scene.add(grupa)
    const mete = [], mjesta = {}, grupe = {}
    for (const r of regali) {
      const g = new THREE.Group()
      grupe[r.id] = g
      g.position.set(r.x, 0, r.z); g.rotation.y = ROT[r.okrenut] ?? 0; grupa.add(g)
      const drvo = r.vrsta === 'metal' ? 0x24408f : 0xc8924f, deb = 0.025, n = Math.max(1, r.police)
      for (const sx of [-1, 1]) { const b = kutija(deb, r.visina, r.dubina, drvo); b.position.set(sx * (r.sirina / 2 - deb / 2), r.visina / 2, 0); g.add(b) }
      const leda = kutija(r.sirina, r.visina, 0.01, r.vrsta === 'metal' ? 0x2a4a9c : 0xd9a866); leda.position.set(0, r.visina / 2, r.dubina / 2 - 0.005); g.add(leda)
      const korak = r.visina / n
      for (let i = 0; i <= n; i++) { const p = kutija(r.sirina - 2 * deb, deb, r.dubina, drvo); p.position.set(0, i === 0 ? 0.04 : i * korak, 0); g.add(p) }
      for (let j = 1; j <= n; j++) {
        const y0 = (j - 1) * korak + (j === 1 ? 0.05 : deb), vis = korak - deb - 0.02
        // Police se broje ODOZGO (Toni 04.12.2026.): P1 = najviša, Pn = najniža.
        const pol = n - j + 1
        // prebrojani artikli na polici: narančaste kutije (koliko artikala, max 6)
        const broj = brojPoMjestu[`${r.id}:${pol}`] || 0
        const nk = Math.min(6, broj)
        for (let k = 0; k < nk; k++) {
          const bw = (r.sirina - 0.1) / 6 * 0.85
          const bx = kutija(bw, Math.min(vis * 0.7, 0.25), r.dubina * 0.7, 0xe8740c)
          bx.position.set(-r.sirina / 2 + 0.05 + (k + 0.5) * (r.sirina - 0.1) / 6, y0 + Math.min(vis * 0.7, 0.25) / 2, 0.02); g.add(bx)
        }
        const meta = kutija(r.sirina - 0.06, vis, r.dubina + 0.04, 0xffffff, 0)
        meta.position.set(0, y0 + vis / 2, 0); meta.material.depthWrite = false
        meta.userData = { regal_id: r.id, polica: pol }
        g.add(meta); mete.push(meta); mjesta[`${r.id}:${pol}`] = meta
      }
      // cijeli regal kao meta (za način „Regali")
      const cijeli = kutija(r.sirina, r.visina, r.dubina + 0.04, 0xffffff, 0)
      cijeli.position.set(0, r.visina / 2, 0); cijeli.material.depthWrite = false; cijeli.visible = false
      cijeli.userData = { regal_id: r.id, polica: null, cijeli: true }; g.add(cijeli); mjesta[`${r.id}:0`] = cijeli
      // natpis je dijete regala → pri povlačenju ide s njim
      const nat = natpis(r.oznaka); nat.position.set(0, r.visina + 0.22, -0.3); g.add(nat)
      g.updateMatrixWorld(true)
    }
    s.mete = mete; s.mjesta = mjesta; s.grupe = grupe
    s.osvjeziIsticanje?.()
  }, [regali, brojPoMjestu])

  // Isticanje odabrane police / regala (+ let kamere kad se promijeni odabir).
  useEffect(() => {
    const s = ref.current
    const istakni = (leti) => {
      const { isticanje, okvir } = s
      if (!isticanje) return
      const kljuc = odabrano ? `${odabrano.regal_id}:${nacin === 'regali' ? 0 : (odabrano.polica || 0)}` : null
      const m = kljuc && s.mjesta ? s.mjesta[kljuc] : null
      // Prolazi su uski (~1,3 m): kad je nešto odabrano, ostali regali postanu prozirni.
      const sel = m ? s.grupe?.[odabrano.regal_id] : null
      const mi = izvor && nacin !== 'regali' && s.mjesta ? s.mjesta[`${izvor.regal_id}:${izvor.polica}`] : null
      if (s.okvirIzvor) {
        s.okvirIzvor.visible = !!mi
        if (mi) {
          const g = mi.geometry.parameters
          mi.getWorldPosition(s.okvirIzvor.position); mi.getWorldQuaternion(s.okvirIzvor.quaternion)
          s.okvirIzvor.scale.set(g.width + 0.07, g.height + 0.05, g.depth + 0.07)
        }
      }
      for (const g of Object.values(s.grupe || {})) {
        const p = !!sel && !mi && g !== sel   // dok se artikl seli, svi regali ostaju vidljivi (bira se cilj)
        g.traverse((o) => {
          if (!o.isMesh || o.userData.regal_id !== undefined) return
          if (o.material.transparent !== p) o.material.needsUpdate = true
          o.material.transparent = p; o.material.opacity = p ? 0.12 : 1; o.material.depthWrite = !p
        })
      }
      if (!m) { isticanje.visible = okvir.visible = false; return }
      const wp = new THREE.Vector3(), q = new THREE.Quaternion()
      m.getWorldPosition(wp); m.getWorldQuaternion(q)
      const p = m.geometry.parameters
      for (const o of [isticanje, okvir]) { o.visible = true; o.position.copy(wp); o.quaternion.copy(q); o.scale.set(p.width + 0.04, p.height + 0.02, p.depth + 0.04) }
      if (leti) {
        const naprijed = new THREE.Vector3(0, 0, -1).applyQuaternion(q)
        const poz = wp.clone().add(naprijed.multiplyScalar(3.2)); poz.y = wp.y + 1.6
        s.leti(poz, wp.clone())
      }
    }
    s.osvjeziIsticanje = () => istakni(false)
    istakni(!!odabrano?.leti)
  }, [odabrano, nacin, izvor?.regal_id, izvor?.polica])

  useEffect(() => {
    if (!pogled) return
    const s = ref.current
    if (pogled.vrsta === 'odozgo') s.odozgo?.()
    else s.pocetno?.()
  }, [pogled])

  return <div ref={mountRef} className="skl3d-platno" />
}
