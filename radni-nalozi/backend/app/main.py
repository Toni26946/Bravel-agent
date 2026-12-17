"""Bravel Radni Nalozi — FastAPI aplikacija (backend)."""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders

from . import auto_popuni
from . import evidencija_radnici
from . import skupine
from . import auto_slanje
from . import flota
from . import kraj_smjene
from . import podsjetnici
from . import pregledi_auto
from .config import settings
from .database import Base, SessionLocal, engine
from .migrate import migrate
from .routers import auth, dijelovi, dispecer, evidencija, integracije, korisnici, nalozi, narudzbe, paznja, plan, poslovodja, prijave, primke, push, stete, ucinak, vozaci, vozila, zaduzenja
from .routers.vozaci import seed_vozaci
from .norme import seed_norme, uskladi_norme
from .obracun_radione import auto_sync_pri_pokretanju
from .routers import flota as flota_router
from .routers import imenik as imenik_router
from .routers import karta as karta_router
from .routers import samostalno as samostalno_router
from .routers import cartec as cartec_router
from .routers import valjci as valjci_router
from .routers import slobodni_vozaci as slobodni_vozaci_router
from .routers import video as video_router
from .routers import alat_radnika as alat_radnika_router
from .routers import inventura as inventura_router
from .routers import poveznica_lozinke as poveznica_lozinke_router
from .routers import nocni_test as nocni_test_router
from .routers import specijalni_alat as specijalni_alat_router
from .routers import alat_radione as alat_radione_router
from .routers import radiona3d as radiona3d_router
from .routers import cijene as cijene_router
from .routers import ponude as ponude_router
from .routers import tko_sto_radi as tko_sto_radi_router
from .routers import gume as gume_router
from .routers import za_potvrdu as za_potvrdu_router
from .routers import automatika_rn as automatika_rn_router
from .routers import evidencija_artikala as evidencija_artikala_router
from .seed import (
    backfill_povijest_gotovih,
    jednokratna_reaktivacija_roka,
    jednokratno_deaktiviraj_bivse,
    jednokratno_reset_borovyk_gb174,
    oznaci_narucitelje_akshay_marina,
    osiguraj_anamariju_skladiste,
    osiguraj_mirelu_skladiste,
    osiguraj_mihaela_i_zvonimira,
    osiguraj_pristup_zvonimir,
    ukloni_duplikat_mihael,
    jednokratno_sakrij_duplikat_primke,
    uvezi_evidenciju_iz_gs,
    uvezi_evidenciju_novo_gs,
    uvezi_sifre_iz_gs,
    spoji_azinovica,
    subote_bez_15,
    teren_vremena,
    subote_x15_od_rujna,
    migriraj_zaduzene_u_radnike,
    ocisti_mjerace_bez_radnika,
    osiguraj_kovacevica,
    oznaci_neprijavljene_radnike,
    osiguraj_aktivnog_voditelja,
    osiguraj_poslovodju,
    osiguraj_dodatne_korisnike,
    osiguraj_vlasnika,
    osiguraj_vozilo_483,
    obavijesti_osvjezi,
    preimenuj_naslove_naloga,
    seed,
    seed_radnici,
    uvezi_povijest_rada,
    uvezi_vozila_matica,
    uvezi_preglede_iz_gs,
    ispravi_preglede_v2,
    popuni_vrijedi_do_v1,
    uskladi_preglede_gs_v3,
    uvezi_vozace_gb,
)

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("app")


async def _demo_lifespan():
    """DEMO instanca: bez Bravelovih uvoza i bez ijedne pozadinske petlje koja ide van —
    samo izmišljeni podaci (app/demo.py) i lažni GPS za kartu."""
    from . import demo
    demo.blokiraj_vanjske_veze()
    Base.metadata.create_all(bind=engine)
    migrate(engine)
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        osvjezi = demo.treba_osvjeziti(db)
    if osvjezi:
        await asyncio.to_thread(demo.resetiraj)
    await asyncio.to_thread(demo.osvjezi_gps)
    task = asyncio.create_task(demo.petlja())
    log.info("DEMO Radni nalozi spreman (vanjske veze isključene).")
    return task


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.demo:
        demo_task = await _demo_lifespan()
        yield
        demo_task.cancel()
        return
    Base.metadata.create_all(bind=engine)
    migrate(engine)
    Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
    with SessionLocal() as db:
        seed(db)
        seed_radnici(db)
        uvezi_povijest_rada(db)
        migriraj_zaduzene_u_radnike(db)
        osiguraj_aktivnog_voditelja(db)
        jednokratna_reaktivacija_roka(db)
        osiguraj_dodatne_korisnike(db)
        osiguraj_vlasnika(db)
        jednokratno_deaktiviraj_bivse(db)
        uvezi_evidenciju_iz_gs(db)
        uvezi_sifre_iz_gs(db)
        osiguraj_mihaela_i_zvonimira(db)
        osiguraj_pristup_zvonimir(db)
        ukloni_duplikat_mihael(db)
        jednokratno_sakrij_duplikat_primke(db)
        uvezi_evidenciju_novo_gs(db)
        spoji_azinovica(db)
        subote_bez_15(db)
        teren_vremena(db)
        subote_x15_od_rujna(db)
        preimenuj_naslove_naloga(db)
        ocisti_mjerace_bez_radnika(db)
        backfill_povijest_gotovih(db)
        oznaci_neprijavljene_radnike(db)
        osiguraj_poslovodju(db)
        osiguraj_kovacevica(db)
        osiguraj_vozilo_483(db)
        uvezi_vozila_matica(db)
        uvezi_preglede_iz_gs(db)
        ispravi_preglede_v2(db)
        popuni_vrijedi_do_v1(db)
        uskladi_preglede_gs_v3(db)   # GS PERIODIČKI se više ne vodi (08.12.2026.)
        uvezi_vozace_gb(db)
        obavijesti_osvjezi(db)
        seed_vozaci(db)
        seed_norme(db)
        uskladi_norme(db)
        pregledi_auto.ocisti_jednokratno(db)   # makni poplavu auto-pregleda iz prve verzije
        pregledi_auto.ocisti_ne_kamione(db)    # makni auto-preglede s malih auta/ne-kamiona
        jednokratno_reset_borovyk_gb174(db)    # makni lažni mjerač (stari bug) Borovyku na GB174
        oznaci_narucitelje_akshay_marina(db)   # „Naručio…" + Akshay i Marina (#764)
        osiguraj_anamariju_skladiste(db)       # Anamarija = skladištarka uz Akshaya (14.12.2026.)
        osiguraj_mirelu_skladiste(db)          # Mirela Azinović (ured) = račun skladištara (17.12.2026.)
        evidencija_radnici.oznaci_postojece(db)   # evidencija radnog vremena = samo radnici radione (17.12.2026.)
        auto_popuni.jednokratno_ocisti_rucni_red(db)   # red mehaničara od 19.11.2026. ide po prioritetima
        auto_popuni.jednokratno_dodjele_u_prijedloge(db)   # auto-popunjavanje samo predlaže (25.11.2026.)
        skupine.jednokratno_popuni(db)                 # kućice „što tko radi" iz povijesti (20.11.2026.)
        skupine.jednokratno_razdvoji_zavarivanje(db)   # zavarivanje odvojeno od limarije (#365, 23.11.2026.)
        skupine.jednokratno_razdvoji_v2(db)            # kočnice/ovjes/pneumatika, elektrika/dijagnostika/klima posebno (23.11.2026.)
        auto_sync_pri_pokretanju(db)
    # Lozinke vidljive vlasniku: jednokratno prepoznaj stare zadane (bcrypt je spor → pozadina).
    from .lozinke_vidljive import pokreni_u_pozadini as _lozinke_bg
    _lozinke_bg()
    # Flota OS (GPS) nadzor — pokreni samo ako je konfigurirano.
    flota_task = None
    if flota.konfigurirano():
        flota_task = asyncio.create_task(flota.petlja())
    else:
        log.info("Flota GPS integracija nije konfigurirana (preskačem).")
    # Podsjetnici za parkiranje nezaduženih šlepa (radi i bez GPS-a; detekcija koristi Flota OS).
    parking_task = asyncio.create_task(podsjetnici.petlja())
    # Kraj smjene (pitanje "gotov za danas / ostaješ dulje") — radi tek kad se upali.
    kraj_task = asyncio.create_task(kraj_smjene.petlja())
    # Podsjetnik „vrati specijalni alat" 15 min prije kraja radnog vremena (Veljko #584).
    from . import alat_podsjetnik
    alat_task = asyncio.create_task(alat_podsjetnik.petlja())
    # Podsjetnik skladištaru kad naručeni dio kasni (rok isporuke, 07.12.2026.).
    from . import narudzbe_kasni
    kasni_task = asyncio.create_task(narudzbe_kasni.petlja())
    # Jutarnje auto-slanje plana (okida se kad vlasnik zakaže termin; inače miruje).
    auto_task = asyncio.create_task(auto_slanje.petlja())
    # Auto-operacije za periodične provjere (~2 tjedna prije roka → operacija u nalogu).
    pregledi_task = asyncio.create_task(pregledi_auto.petlja())
    # Obavijest pregledaru kad je vozilo gotovo osim njegovih operacija (WhatsApp).
    pregledi_obav_task = asyncio.create_task(pregledi_auto.petlja_obavijesti())
    # Izdatnice: kad se nalog zatvori, neposlani dijelovi sami idu u Apross (02.12.2026.).
    from . import izdatnice_auto
    izd_task = asyncio.create_task(izdatnice_auto.petlja())
    # Kamere radione ne daju sliku → poruka poslovođi u radno vrijeme (Toni 08.12.2026.).
    from . import radiona_kamere
    kamere_task = asyncio.create_task(radiona_kamere.petlja())
    # Dnevni podsjetnik skladištaru za inventuru (Toni 09.12.2026.; prekidač INVENTURA_PODSJETNIK_ON).
    from . import inventura_podsjetnik
    inventura_task = asyncio.create_task(inventura_podsjetnik.petlja())
    # „Ušlo, nije izašlo": tjedni WhatsApp skladištaru (ugašeno dok se ne upali, 09.12.2026.).
    from . import neizdano
    neizdano_task = asyncio.create_task(neizdano.petlja())
    # Samoučenje pragova prijedloga skladišta: probni račun noću 22–05 h (Toni 14.12.2026.).
    from . import samoucenje
    samoucenje_task = asyncio.create_task(samoucenje.petlja())
    # 📱 Broj vozača koji čeka Flotu (kartica „Pitaj vozača za broj") — ponovni pokušaj svakih 10 min.
    from . import pitaj_broj
    pitaj_broj_task = asyncio.create_task(pitaj_broj.petlja())
    log.info("Bravel Radni Nalozi backend spreman.")
    yield
    if flota_task:
        flota_task.cancel()
    parking_task.cancel()
    kraj_task.cancel()
    alat_task.cancel()
    kasni_task.cancel()
    auto_task.cancel()
    pregledi_task.cancel()
    pregledi_obav_task.cancel()
    izd_task.cancel()
    kamere_task.cancel()
    inventura_task.cancel()
    neizdano_task.cancel()
    samoucenje_task.cancel()
    pitaj_broj_task.cancel()


# Bez javnih /docs, /redoc i /openapi.json — popis svih ruta ne treba biti javan.
app = FastAPI(title="Bravel Radni Nalozi", version="1.0.0", lifespan=lifespan,
              docs_url=None, redoc_url=None, openapi_url=None)


# Poruke o greškama na jeziku korisnika (Toni 07.12.2026.): aplikacija šalje X-Jezik;
# za svaki jezik osim hrvatskog poruka ide na engleskom (poruke_en.py).
from fastapi.exception_handlers import http_exception_handler as _zadani_http_handler  # noqa: E402
from starlette.exceptions import HTTPException as _StarletteHTTPException  # noqa: E402


@app.exception_handler(_StarletteHTTPException)
async def _greska_na_jeziku(request: Request, exc: _StarletteHTTPException):
    jezik = request.headers.get("x-jezik")
    if settings.demo and isinstance(exc.detail, str):
        from .demo import brendiraj
        exc = _StarletteHTTPException(status_code=exc.status_code, detail=brendiraj(exc.detail), headers=exc.headers)
    if jezik and isinstance(exc.detail, str):
        from .poruke_en import prevedi
        prevedeno = prevedi(exc.detail, jezik)
        if prevedeno != exc.detail:
            exc = _StarletteHTTPException(status_code=exc.status_code, detail=prevedeno, headers=exc.headers)
    return await _zadani_http_handler(request, exc)


class SigurnosniZaglavlja:
    """Dodaje sigurnosna HTTP zaglavlja — ČISTI ASGI middleware (NE BaseHTTPMiddleware).

    BaseHTTPMiddleware pod prekidom klijenta (česti polling + zatvaranje tabova) zna
    spriječiti čišćenje ovisnosti (get_db `finally`) pa DB veze cure i pool pukne.
    Čisti ASGI wrapper samo doda zaglavlja na http.response.start, bez diranja toka.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")

        async def send_s_zaglavljima(message):
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                h.setdefault("X-Content-Type-Options", "nosniff")
                # Plan radione je u <iframe> (isti origin) → SAMEORIGIN; inače DENY.
                h["X-Frame-Options"] = "SAMEORIGIN" if path == "/plan-demo.html" else "DENY"
                h.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
                h.setdefault("Permissions-Policy", "geolocation=(), camera=(self), microphone=(self)")
                h.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
            await send(message)

        await self.app(scope, receive, send_s_zaglavljima)


app.add_middleware(SigurnosniZaglavlja)


class DemoBrend:
    """Samo DEMO: u JSON/HTML odgovorima backenda zamijeni naziv firme (demo.brendiraj),
    da se ni iz jedne poruke/stranice ne vidi pravi naziv. Čisti ASGI (vidi gore)."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        from .demo import brendiraj
        pocetak: dict = {}
        tijelo: list[bytes] = []
        zamijeni = False

        async def posalji(message):
            nonlocal zamijeni
            if message["type"] == "http.response.start":
                h = MutableHeaders(scope=message)
                ct = (h.get("content-type") or "").lower()
                zamijeni = ("json" in ct or "text/html" in ct) and "content-encoding" not in h
                if not zamijeni:
                    await send(message)
                    return
                pocetak.update(message)
                return
            if message["type"] == "http.response.body" and zamijeni:
                tijelo.append(message.get("body", b""))
                if message.get("more_body"):
                    return
                novo = brendiraj(b"".join(tijelo).decode("utf-8", "replace")).encode("utf-8")
                h = MutableHeaders(scope=pocetak)
                h["content-length"] = str(len(novo))
                await send(pocetak)
                await send({"type": "http.response.body", "body": novo, "more_body": False})
                return
            await send(message)

        await self.app(scope, receive, posalji)


if settings.demo:
    app.add_middleware(DemoBrend)

# CORS: kad su domene eksplicitno navedene dopuštamo kolačiće/kredencijale;
# uz zamjenski znak "*" (razvoj) kredencijali se ne smiju kombinirati.
_cors = settings.cors_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors,
    allow_credentials=_cors != ["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.middleware("http")
async def samo_citanje_nocni_test(request: Request, call_next):
    """Token noćnog testa ("ro") ne smije NIŠTA mijenjati — ni rute koje ne traže prijavu."""
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        auth_h = request.headers.get("authorization") or ""
        if auth_h.lower().startswith("bearer "):
            import jwt as _jwt
            from fastapi.responses import JSONResponse
            from .config import jwt_secret
            try:
                ro = _jwt.decode(auth_h[7:].strip(), jwt_secret(), algorithms=[settings.jwt_algorithm]).get("ro")
            except Exception:  # noqa: BLE001 — neispravan token rješava sama ruta (401)
                ro = False
            if ro:
                return JSONResponse({"detail": "Noćni test smije samo čitati"}, status_code=403)
    return await call_next(request)


# Poslužuj uploadane fotografije
Path(settings.upload_dir).mkdir(parents=True, exist_ok=True)
app.mount("/uploads", StaticFiles(directory=settings.upload_dir), name="uploads")

app.include_router(auth.router, prefix="/api")
app.include_router(korisnici.router, prefix="/api")
app.include_router(vozila.router, prefix="/api")
app.include_router(prijave.router, prefix="/api")
app.include_router(nalozi.router, prefix="/api")
app.include_router(plan.router, prefix="/api")
app.include_router(stete.router, prefix="/api")
app.include_router(primke.router, prefix="/api")
app.include_router(evidencija.router, prefix="/api")
app.include_router(dijelovi.router, prefix="/api")
app.include_router(push.router, prefix="/api")
app.include_router(zaduzenja.router, prefix="/api")
app.include_router(vozaci.router, prefix="/api")
app.include_router(poslovodja.router, prefix="/api")
app.include_router(paznja.router, prefix="/api")
app.include_router(ucinak.router, prefix="/api")
app.include_router(flota_router.router, prefix="/api")
app.include_router(karta_router.router, prefix="/api")   # 🗺 Karta radione (07.12.2026.)
app.include_router(imenik_router.router, prefix="/api")
app.include_router(dispecer.router, prefix="/api")
app.include_router(samostalno_router.router, prefix="/api")
app.include_router(integracije.router, prefix="/api")
app.include_router(narudzbe.router, prefix="/api")
app.include_router(cartec_router.router, prefix="/api")
app.include_router(valjci_router.router, prefix="/api")
app.include_router(slobodni_vozaci_router.router, prefix="/api")
app.include_router(video_router.router, prefix="/api")
app.include_router(alat_radnika_router.router, prefix="/api")
app.include_router(inventura_router.router, prefix="/api")
app.include_router(poveznica_lozinke_router.router, prefix="/api")
app.include_router(nocni_test_router.router, prefix="/api")
app.include_router(specijalni_alat_router.router, prefix="/api")
app.include_router(alat_radione_router.router, prefix="/api")
app.include_router(radiona3d_router.router, prefix="/api")
app.include_router(cijene_router.router, prefix="/api")   # 💶 Nabava → Cijene dijelova (08.12.2026.)
app.include_router(ponude_router.router, prefix="/api")   # 💶 Nabava → ponude za dijelove (15.12.2026.)
app.include_router(tko_sto_radi_router.router, prefix="/api")   # 👥 Tko što radi (08.12.2026.)
app.include_router(gume_router.router, prefix="/api")     # 🛞 Evidencija guma (08.12.2026.)
app.include_router(evidencija_artikala_router.router, prefix="/api")   # 🧾 Skladište → Evidencija artikala (17.12.2026.)
app.include_router(za_potvrdu_router.router, prefix="/api")   # ✅ Skladište → Za potvrdu (14.12.2026.)
app.include_router(automatika_rn_router.router, prefix="/api")   # Flota OS → Automatika: RN djelatnici (read-only, servisni ključ)
# Login-less stranica mehaničara /z/<token> — registrirana PRIJE SPA catch-alla.
app.include_router(dispecer.page_router)


@app.get("/api/zdrav")
def zdrav():
    return {"status": "ok"}


# --- Posluživanje izgrađenog PWA frontenda (SPA) -----------------------------
_dist = Path(settings.frontend_dist)
# Datoteke koje browser NIKAD ne smije poslužiti iz keša bez provjere sa
# serverom — inače nakon deploya ostane stari index.html koji gađa obrisane
# (hashirane) assete → bijeli ekran. ETag/Last-Modified i dalje vrijede pa je
# revalidacija jeftina (304 kad nema promjene). Hashirani /assets/* se smiju
# keširati zauvijek jer im se ime mijenja svaki build.
_BEZ_KESA = {"index.html", "sw.js", "registerSW.js", "manifest.webmanifest", "valjci.webmanifest"}


def _spa_response(datoteka: Path) -> FileResponse:
    odgovor = FileResponse(datoteka)
    if datoteka.name in _BEZ_KESA or datoteka.suffix == ".html":
        odgovor.headers["Cache-Control"] = "no-cache"
    return odgovor


def _valjci_index(index: Path) -> Response:
    """Valjci su ZASEBNA aplikacija: već u HTML-u (ne tek iz JS-a) svoj manifest, naslov,
    boja i ikona — inače Chrome pri „Dodaj na početni zaslon" vidi manifest Naloga i
    stavi ih u aplikaciju Bravel Nalozi (Toni 19.11.2026.)."""
    import re
    html = index.read_text(encoding="utf-8")
    html = re.sub(r'href="/manifest\.webmanifest"', 'href="/valjci.webmanifest"', html)
    if "valjci.webmanifest" not in html:
        html = html.replace("</head>", '<link rel="manifest" href="/valjci.webmanifest"></head>')
    html = re.sub(r"<title>.*?</title>", "<title>Valjci</title>", html, flags=re.S)
    html = html.replace('content="#0d47a1"', 'content="#e65100"')
    html = re.sub(r'<link rel="icon"[^>]*>', '<link rel="icon" type="image/png" href="/icons/valjci-192.png" />', html)
    html = re.sub(r'<link rel="apple-touch-icon"[^>]*>', '<link rel="apple-touch-icon" href="/icons/valjci-192.png" />', html)
    return Response(content=html, media_type="text/html", headers={"Cache-Control": "no-cache"})


def _unutar_dist(putanja: str) -> Path | None:
    """Putanja iz URL-a → stvarna datoteka, ali SAMO ako je unutar mape frontenda.
    Sigurnost (17.12.2026.): bez ove provjere je `/..%2F..%2Fdata%2Fradni_nalozi.db` (ili
    apsolutna putanja) BEZ PRIJAVE vraćao bazu s korisnicima. Izvan mape → None."""
    if "\\" in putanja or "\x00" in putanja:
        return None   # obrnuta kosa crta nije dio nijedne naše putanje (na Windowsima je razdjelnik mapa)
    try:
        korijen = _dist.resolve()
        datoteka = (korijen / putanja).resolve()
    except (OSError, ValueError):
        return None
    return datoteka if datoteka.is_relative_to(korijen) else None


def spa(putanja: str, request: Request):
    """Izgrađeni frontend: postojeća datoteka ili (SPA) index.html. Bez prijave — zato smije
    dati ISKLJUČIVO datoteke iz mape frontenda."""
    if putanja.startswith(("api/", "uploads/")):
        raise HTTPException(status_code=404, detail="Not found")
    datoteka = _unutar_dist(putanja)
    if datoteka is None:
        # „..", apsolutna putanja i sl. → izvan frontenda (baza, tajne) — NIKAD ne poslužuj.
        raise HTTPException(status_code=404, detail="Not found")
    if putanja and datoteka.is_file():
        return _spa_response(datoteka)
    index = _dist / "index.html"
    if (putanja == "valjci" or putanja.startswith("valjci/")) and index.is_file():
        return _valjci_index(index)
    if index.is_file():
        return _spa_response(index)
    raise HTTPException(status_code=404, detail="Frontend nije izgrađen")


if _dist.is_dir():
    # Statičke datoteke (assets, ikone) i SPA fallback na index.html.
    app.mount("/assets", StaticFiles(directory=_dist / "assets"), name="assets")
    app.get("/{putanja:path}")(spa)
    log.info("Poslužujem frontend iz %s", _dist)

