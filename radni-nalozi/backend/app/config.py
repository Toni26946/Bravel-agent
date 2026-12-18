"""Konfiguracija aplikacije (čita se iz env varijabli / .env)."""
import logging
import os
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

log = logging.getLogger("config")

# Placeholder koji se NE smije koristiti u produkciji.
_ZADANA_TAJNA = "promijeni-me-u-produkciji"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Baza: Postgres u produkciji, SQLite kao fallback za lokalni razvoj.
    database_url: str = "sqlite:///./radni_nalozi.db"

    # JWT
    jwt_secret: str = _ZADANA_TAJNA
    jwt_algorithm: str = "HS256"
    jwt_expire_minutes: int = 60 * 24 * 7  # 7 dana

    # Upload fotografija
    upload_dir: str = "./uploads"
    max_upload_mb: int = 15
    # Smanjivanje slika pri uploadu (da se brzo otvaraju i manje zauzimaju):
    # najdulja stranica slike se skalira na ovoliko px (0 = ne diraj), JPEG kvaliteta.
    slika_max_px: int = 1600
    slika_kvaliteta: int = 82

    # Izgrađeni frontend (PWA). Ako mapa postoji, backend je poslužuje na "/".
    frontend_dist: str = "./static"

    # CORS (zarezom odvojene domene; "*" = sve)
    cors_origins: str = "*"

    # AI glasovni unos (Claude) — opcionalno; ako prazno, endpoint vraća 503
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-haiku-4-5-20251001"
    # Čitanje otpremnica (vizualno, gust dokument) — jači model za točnost; pada na anthropic_model.
    # (Sonnet 4.5 se gasi 30.11.2026. → prebačeno na Sonnet 5.5, #376)
    anthropic_vision_model: str = "claude-sonnet-5-5"
    # 📺 Upute iz videa (titlovi → koraci/dijelovi/alat) — jači model, rijetko se zove.
    anthropic_video_model: str = "claude-sonnet-5-5"

    # Web Push (VAPID) — opcionalno; ako prazno, push se ne šalje
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:info@bravel.hr"

    # Flota OS (GPS) — obavijest kad vozilo napusti radionu, a nalog je još u radu.
    # Radi samo ako su postavljeni pristup (ključ ili račun) i koordinate radione.
    flota_api_base: str = "https://bravel-flota-os-api.fly.dev"
    flota_service_key: str = ""          # X-Service-Key (M2M) — fly secret
    # Servisni pristup U DRUGOM SMJERU: Flota OS piše u naš dnevnik prikapčanja
    # (zaglavlja X-Servis-Kljuc + X-Korisnik s imenom osobe koja je promjenu napravila).
    servis_kljuc: str = ""               # SERVIS_KLJUC — fly secret (Flota OS M2M)
    # Zaseban READ-ONLY ključ samo za /evidencija/obracun (vanjski obračun).
    # Ne dijeli ga s Flota OS M2M ključem — obračun je javna stranica.
    obracun_kljuc: str = ""              # OBRACUN_KLJUC — fly secret
    # Zaseban ključ za UPIS (POST /poslovodja/obracun-uvoz) — samo Tonijeva lokalna skripta.
    # OBRACUN_KLJUC je u pregledniku voditelja pa smije samo čitati. Prazno = uvoz zatvoren.
    obracun_uvoz_kljuc: str = ""         # OBRACUN_UVOZ_KLJUC — fly secret
    # Korisnička imena koja NISU radnici radione (uprava, korisnici portala) — ne idu u
    # evidenciju radnog vremena ni u izvoz za obračun. Zarezom odvojeno.
    # 16.11.2026. Toni: sakrij i Nikolu, Lauru (ured, samo skladište) i TEST mehaničara.
    # 06.12.2026.: + Darko (Tonijev stric, samo portal kao Velimir) i račun noćnog testa.
    evidencija_bez: str = "toni,velimir.jendris,darko.jendris,nikola.jendris,kraljicek.laura,test.meh.tok,nocni-test"
    # Radnici koji tek POČINJU raditi: „ime:YYYY-MM-DD" (korisničko ime ili dio imena), zarezom.
    # U evidenciji se ne prikazuju u mjesecima PRIJE datuma početka (osim ako već imaju upisane sate).
    # 15.12.2026. Toni (#865): Anamarija skrivena do 10.01.2027. (tada mijenja Akshaya u skladištu).
    evidencija_od: str = "anamarija:2027-01-10"
    # Imenik telefona — ČITANJE iz Flota OS-a (GET /api/imenik, zaglavlje X-Imenik-Kljuc).
    # Isti fly secret IMENIK_KLJUC i na Floti. Prazno = imenik prikazuje poruku „nije povezan".
    imenik_kljuc: str = ""               # IMENIK_KLJUC — fly secret
    # Zaseban ključ za UPIS u imenik — Flota ga prihvaća SAMO za odjel RADIONA. Prazno = upis isključen.
    imenik_radiona_kljuc: str = ""       # IMENIK_RADIONA_KLJUC — fly secret
    flota_email: str = ""                # alternativa: lokalni račun (12 h JWT)
    flota_lozinka: str = ""
    radiona_lat: float = 0.0
    radiona_lon: float = 0.0
    radiona_radius_m: int = 2000         # geokrug oko radione (metri) — alarm „izašao" (2 km)
    spremni_radius_m: int = 5000         # kamion je „spreman u radioni" dok je unutar ovog kruga
    flota_interval_s: int = 60           # koliko često provjeravati (Flota keš je 30 s)
    flota_max_starost_s: int = 1800      # ignoriraj GPS stariji od ovoga (izbjegni lažne alarme)

    # Obračun radione — izvor stvarnih plaća servisera za kalibraciju €/norma-sat.
    # Stara javna kopija (surge.sh) je UGAŠENA 17.12.2026. — adresa je slobodna, pa bi je
    # mogao zauzeti bilo tko i podmetnuti podatke. Zato je dohvat sa stranice zadano
    # ISKLJUČEN (prazno): vrijedi zadnja izračunata stopa, a novu šalje živi Obračun
    # (bravel-obracun.fly.dev, iza prijave) rutom POST /api/poslovodja/obracun-uvoz uz ključ.
    obracun_url: str = ""

    # APROSS / Zagreb Data — API za skladišne dokumente (šifrarnici, stanje zalihe,
    # kreiranje primki/artikala u ERP-u). Dvostruka autentifikacija: API-KEY u URL-u
    # + HTTP Basic (korisnik/lozinka). Sve se dostavlja sigurnim kanalom (fly secrets).
    # Prazan API-KEY = integracija isključena (endpointi vraćaju „nije povezano").
    aross_base: str = "https://bravel-api-test.zgdata.hr/api5"  # bez završnog / i bez ključa
    aross_api_key: str = ""              # AROSS_API_KEY — fly secret (dio URL-a)
    aross_user: str = ""                 # AROSS_USER — Basic Auth korisnik — fly secret
    aross_pass: str = ""                 # AROSS_PASS — Basic Auth lozinka — fly secret

    # AI Poslovođa — vidljiva SAMO ovom korisničkom imenu (dok nije spremno za sve).
    # Prazno = fallback na voditelja (da se ne zaključa).
    ai_poslovodja_user: str = "toni"
    # Lozinka za seed račun vlasnika (fly secret VLASNIK_LOZINKA) — samo ako račun
    # treba tek kreirati. Ako prazno — privremena. Postojeći račun se ne dira.
    vlasnik_lozinka: str = ""
    vlasnik_ime: str = "Toni"
    # Tonijev „Moj mozak" smije SAMO čitati učinak AI Poslovođe (jutarnji pregled ponedjeljkom).
    # Zaglavlje X-Mozak-Kljuc; fly secret MOZAK_KLJUC. Prazno = mozak nema pristup.
    mozak_kljuc: str = ""
    # 3D prikaz radione s kamerama (lokalni program na računalu u uredu, projekt radiona-vizualizacija)
    # smije SAMO čitati sažetak plana: GET /plan/radiona, zaglavlje X-Radiona-Kljuc. Ovdje je samo
    # SHA-256 sažetak ključa (nije tajna – iz njega se ključ ne može dobiti), sam ključ je lokalno
    # na tom računalu. Prazno = pristup zatvoren. Toni 02.12.2026.
    radiona_viz_kljuc_sha256: str = ""

    # Dispečer — slanje login-less poveznice zadatka mehaničaru preko bravel-agenta.
    # SIGURNOST: slanje je ugašeno dok se izričito ne upali, i to samo odabranim brojevima.
    dispecer_wa_on: bool = False          # glavni prekidač slanja poveznica mehaničarima
    dispecer_test_broj: str = ""          # ako postavljeno → SVE poveznice idu na OVAJ broj (test)
    dispecer_wa_imena: str = ""           # allowlista imena mehaničara koji smiju primati (zarez; prazno = nitko)
    bravel_agent_url: str = ""            # baza bravel-agent web_api (npr. https://bravel-agent.fly.dev)
    bravel_agent_kljuc: str = ""          # X-Api-Key za bravel-agent (fly secret)
    # Zaliha zadataka u pripremi po mehaničaru: čim krene raditi zadatak iz pripreme
    # i ostane manje od ovoliko u redu → obavijest poslovođi da dopuni.
    dispecer_zaliha: int = 2
    # Javni URL ovog portala (za poveznice iz pozadinskih zadataka, bez Requesta).
    javni_url: str = "https://bravel-radni-nalozi.fly.dev"
    # 🗺 Google karta (Veljko #606, Toni odabrao „a” 11.12.2026.): isti ključ kao Flota OS (fly secret
    # GOOGLE_MAPS_KLJUC). Besplatno je 100.000 pločica mjesečno za obje aplikacije zajedno, pa RN smije
    # najviše `google_plocice_prag` mjesečno; poslije toga i bez ključa karta je besplatna Esri.
    google_maps_kljuc: str = ""
    # Prijava preko Googlea (Toni 18.12.2026.): client ID klijenta „Bravel portali" (isti kao Flota OS) —
    # javan podatak, NIJE tajna (fly.toml [env] GOOGLE_CLIENT_ID). Prazno = gumba nema. Tajna (client
    # secret) se ne koristi: preglednik dobije potpisanu potvrdu, a mi je provjerimo (google_prijava.py).
    google_client_id: str = ""
    google_plocice_prag: int = 20000
    # Aplikacija Valjci (vlastita adresa) i tko dobiva WhatsApp kad valjci rade bez upisanog
    # vozila (korisnička imena, zarezom) — Toni 19.11.2026.: Zvonimir Azinović i Dominik Bahal.
    valjci_url: str = "https://bravel-valjci.fly.dev"
    valjci_upozorenje_korisnici: str = "zvonimir.azinovic,dominik.bahal"
    # Verzija izgradnje (git SHA) — proslijedi je deploy preko `flyctl deploy --env APP_VERZIJA`.
    # Na promjenu verzije pri startu šaljemo voditeljima push „osvježi" (vidi obavijesti_osvjezi).
    # Prazno (lokalno/dev) → obavijest se ne šalje.
    app_verzija: str = ""
    # Kratko „što je novo" u toj verziji (prvi redak commita, bez „Radni nalozi:") — APP_NOVO.
    app_novo: str = ""
    # Kraj smjene: pon–pet 15:00, subota 14:00 → pitaj one koji još rade jesu li
    # gotovi za danas ili ostaju dulje; bez odgovora u 15 min → auto "Nije gotovo".
    # ISKLJUČENO dok se izričito ne upali (da ne dira pravi rad dok se testira).
    kraj_smjene_on: bool = False
    # Podsjetnik „vrati specijalni alat" (Veljko #584): 15 min prije kraja radnog vremena
    # skladištari i radnik dobiju push. WhatsApp radniku ide SAMO ako je ovo upaljeno
    # (poruke radnicima odobrava Toni) — i tada kroz isti kanal i brane kao dispečer.
    alat_podsjetnik_wa_on: bool = False
    # Kamere radione ujutro (pon–pet 7:00–7:30) ne daju sliku (laptop u radioni ugašen / bez
    # interneta): tko dobiva JEDNU poruku taj dan — Toni 08.12.2026.: SAMO Dominik Bahal.
    # Prazno = ne javlja se nikome. Ne dodavati primatelje bez Tonijevog odobrenja.
    # Vidi app/radiona_kamere.py.
    radiona_kamere_dojava_korisnici: str = "dominik.bahal"
    # Dnevni podsjetnik za inventuru skladišta (Toni 09.12.2026.): radnim danom ~08:30 skladištar
    # Akshay dobije WhatsApp (EN) koliko je regala prebrojano + poveznicu na Skladište → Inventura.
    # Kad su svi regali gotovi, podsjetnik se sam gasi (mozak to javi Toniju). Vidi app/inventura_podsjetnik.py.
    inventura_podsjetnik_on: bool = False          # prekidač (fly.toml INVENTURA_PODSJETNIK_ON)
    inventura_podsjetnik_broj: str = "385912319122"   # Akshay (Toni 09.12.2026.)
    inventura_podsjetnik_ime: str = "Akshay"
    inventura_podsjetnik_test_broj: str = ""       # postavljeno → poruka ide SAMO na ovaj broj (proba)

    # DEMO instanca za prodaju (Toni 07.12.2026.): izmišljena radiona, bez Bravelovih podataka
    # i bez ijedne vanjske veze (WhatsApp, Flota, Apross, push, mail). Vidi app/demo.py.
    # Živi portal: uvijek False.
    demo: bool = False
    # 🛞 Gume uz vozilo (18.12.2026.): dok je False, novi ekran i pravilo „samo vozila oko tebe” vidi
    # SAMO voditelj; djelatnicima (vulkanizer, poslovođa) Gume rade kao prije. True tek nakon Tonijeve potvrde.
    gume_uz_vozilo_svima: bool = False

    # Početni voditelj (seed) — kreira se pri prvom pokretanju ako baza je prazna
    seed_admin_username: str = "voditelj"
    seed_admin_password: str = ""   # SEED_ADMIN_PASSWORD; prazno = nasumična (vidljiva vlasniku)
    seed_admin_ime: str = "Glavni voditelj"

    @property
    def cors_list(self) -> list[str]:
        if self.cors_origins.strip() == "*":
            return ["*"]
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()


@lru_cache
def vapid_keypair() -> tuple[str, str]:
    """(public, private) VAPID ključevi u base64url obliku.

    Ako su postavljeni preko env-a (VAPID_PUBLIC_KEY/VAPID_PRIVATE_KEY) koriste se
    oni; inače se jednom generiraju i trajno pohrane uz podatke (na Fly volumenu),
    pa push radi bez ručnog postavljanja tajni. Isti princip kao jwt_secret().
    """
    import base64
    import json

    if settings.vapid_public_key and settings.vapid_private_key:
        return settings.vapid_public_key, settings.vapid_private_key

    datoteka = Path(settings.upload_dir).parent / ".vapid"
    try:
        if datoteka.exists():
            d = json.loads(datoteka.read_text(encoding="utf-8"))
            if d.get("public") and d.get("private"):
                return d["public"], d["private"]
    except (OSError, ValueError):
        pass

    try:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import ec
    except Exception:  # pragma: no cover
        return "", ""

    def _b64u(b: bytes) -> str:
        return base64.urlsafe_b64encode(b).rstrip(b"=").decode()

    priv = ec.generate_private_key(ec.SECP256R1())
    pub_s = _b64u(priv.public_key().public_bytes(
        serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
    priv_s = _b64u(priv.private_numbers().private_value.to_bytes(32, "big"))
    try:
        datoteka.parent.mkdir(parents=True, exist_ok=True)
        datoteka.write_text(json.dumps({"public": pub_s, "private": priv_s}), encoding="utf-8")
        try:
            os.chmod(datoteka, 0o600)
        except OSError:
            pass
        log.warning("VAPID ključevi nisu postavljeni — generirani i pohranjeni u %s.", datoteka)
    except OSError:
        log.error("Ne mogu pohraniti VAPID ključeve; koristim privremene (nestaju uz restart).")
    return pub_s, priv_s


@lru_cache
def jwt_secret() -> str:
    """Vraća efektivni JWT ključ.

    Ako je JWT_SECRET eksplicitno postavljen (env/secret), koristi se. Inače se
    generira nasumičan ključ i trajno pohranjuje uz podatke (npr. na Fly volumenu),
    pa preživljava restarte, ali nikad nije poznati zadani placeholder.
    """
    if settings.jwt_secret and settings.jwt_secret != _ZADANA_TAJNA:
        return settings.jwt_secret

    datoteka = Path(settings.upload_dir).parent / ".jwt_secret"
    try:
        if datoteka.exists():
            postojeci = datoteka.read_text(encoding="utf-8").strip()
            if postojeci:
                return postojeci
        datoteka.parent.mkdir(parents=True, exist_ok=True)
        novi = secrets.token_urlsafe(48)
        datoteka.write_text(novi, encoding="utf-8")
        try:
            os.chmod(datoteka, 0o600)
        except OSError:
            pass
        log.warning(
            "JWT_SECRET nije postavljen — generiran je nasumičan ključ i pohranjen u %s. "
            "Za višestruke instance postavite JWT_SECRET kao tajnu.",
            datoteka,
        )
        return novi
    except OSError:
        # Krajnji fallback: nasumičan ključ po procesu (tokeni ne preživljavaju restart,
        # ali nikad nije nesigurni zadani placeholder).
        log.error("Ne mogu pohraniti JWT ključ; koristim privremeni ključ po procesu.")
        return secrets.token_urlsafe(48)
