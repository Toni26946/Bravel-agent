"""Poruke koje server šalje KORISNIKU (greške na mehaničarskoj stranici, push, WhatsApp
sadržaj) na jeziku te osobe. Toni 07.12.2026.: kad korisnik promijeni jezik, na tom jeziku
mora biti SVE — i obavijesti koje dobiva. Podaci (GB, opis naloga, imena) se ne prevode.

Jezici: hr (zadano), en, uk; ostali jezici aplikacije (hi, pa, ne, bn, ur, ar, fr, tl)
dobivaju engleski. Test `test_jezici.py` pazi da svaki ključ ima hr/en/uk.
"""
JEZICI = ("hr", "en", "uk")
SVI_JEZICI = ("hr", "en", "uk", "hi", "pa", "ne", "bn", "ur", "ar", "fr", "tl")

PORUKE: dict[str, dict[str, str]] = {
    # --- mehaničarska stranica (/z/…) — greške ---
    "poveznica_ne_vrijedi": {
        "hr": "Poveznica ne vrijedi ili je ugašena",
        "en": "This link is not valid or has been turned off",
        "uk": "Посилання недійсне або вимкнене",
    },
    "nema_uredjaja": {
        "hr": "Nedostaje oznaka uređaja",
        "en": "Device ID is missing",
        "uk": "Відсутній ідентифікатор пристрою",
    },
    "nepoznat_posao": {
        "hr": "Nepoznat posao radione",
        "en": "Unknown workshop job",
        "uk": "Невідома робота майстерні",
    },
    "nema_naloga_400": {
        "hr": "Nema otvorenog naloga za GB 400 (radiona). Javi poslovođi.",
        "en": "There is no open work order for GB 400 (workshop). Tell the foreman.",
        "uk": "Немає відкритого наряду для GB 400 (майстерня). Повідом майстра.",
    },
    "jos_tece": {
        "hr": "Još ti teče vrijeme na GB {gb}. Prvo stisni „Gotovo” ili „Nije gotovo”.",
        "en": "Your timer is still running on GB {gb}. First press “Done” or “Not finished”.",
        "uk": "Твій таймер ще працює на GB {gb}. Спочатку натисни «Готово» або «Не завершено».",
    },
    "zadatak_nije_tvoj": {
        "hr": "Zadatak nije tvoj",
        "en": "This task is not yours",
        "uk": "Це завдання не твоє",
    },
    "nepoznat_odgovor": {
        "hr": "Nepoznat odgovor",
        "en": "Unknown answer",
        "uk": "Невідома відповідь",
    },
    # --- WhatsApp sadržaj (ide u predložak poruka_dispecera) ---
    "wa_novi_zadatak": {
        "hr": "Novi zadatak: GB {gb}, {opis}",
        "en": "New task: GB {gb}, {opis}",
        "uk": "Нове завдання: GB {gb}, {opis}",
    },
    "wa_kraj_smjene": {   # {zadatak} = „GB 123 — opis. " ili prazno
        "hr": "Kraj radnog vremena. {zadatak}Klikni je li gotov ili nije (ili ostaješ dulje):",
        "en": "End of working hours. {zadatak}Tap whether it is finished or not (or that you are staying longer):",
        "uk": "Кінець робочого часу. {zadatak}Натисни, чи завершено (або що залишаєшся довше):",
    },
    "wa_vozilo_spremno": {
        "hr": "GB {gb}: vozilo je gotovo, ostalo je još tvoje — {opis}.",
        "en": "GB {gb}: the vehicle is done, only your part is left — {opis}.",
        "uk": "GB {gb}: транспорт готовий, залишилася тільки твоя частина — {opis}.",
    },
    "wa_vrati_alat": {
        "hr": "Za {min} min je kraj radnog vremena. Vrati specijalni alat u radionu: {popis}.",
        "en": "Working hours end in {min} min. Return the special tools to the workshop: {popis}.",
        "uk": "Робочий час закінчується через {min} хв. Поверни спеціальний інструмент у майстерню: {popis}.",
    },
    "wa_neizdano": {   # tjedni podsjetnik skladištaru (09.12.2026.)
        "hr": "{n} dijelova zaprimljeno, a nije izdano dulje od {dani} dana ({iznos} EUR). Molim provjeri: {url}",
        "en": "{n} parts received but not issued for more than {dani} days ({iznos} EUR), please check: {url}",
        "uk": "{n} запчастин отримано, але не видано понад {dani} днів ({iznos} EUR). Будь ласка, перевір: {url}",
    },
    # --- push obavijesti mehaničaru ---
    "push_potvrdi_pocetak": {"hr": "Potvrdi početak", "en": "Confirm start", "uk": "Підтверди початок"},
    # --- podsjetnik skladištaru: naručeni dio kasni (narudzbe_kasni.py) ---
    "push_kasni_naslov": {"hr": "Narudžba kasni", "en": "Order is late", "uk": "Замовлення запізнюється"},
    "kasni_red_dan": {"hr": "{sto} ({za}) od {dob} — {d} dan", "en": "{sto} ({za}) from {dob} — {d} day",
                      "uk": "{sto} ({za}) від {dob} — {d} дн."},
    "kasni_red_dana": {"hr": "{sto} ({za}) od {dob} — {d} dana", "en": "{sto} ({za}) from {dob} — {d} days",
                       "uk": "{sto} ({za}) від {dob} — {d} дн."},
    "kasni_poruka": {"hr": "Kasni: {redovi}. Zovi dobavljača.", "en": "Late: {redovi}. Call the supplier.",
                     "uk": "Запізнюється: {redovi}. Зателефонуй постачальнику."},
    "kasni_skladiste": {"hr": "skladište", "en": "warehouse", "uk": "склад"},
    "kasni_dobavljac": {"hr": "dobavljača", "en": "the supplier", "uk": "постачальника"},
    "push_dodijeljen_nalog": {"hr": "Dodijeljen vam je nalog", "en": "A work order was assigned to you",
                              "uk": "Вам призначено наряд"},
    "push_dio_stigao": {"hr": "Dio je stigao", "en": "The part has arrived", "uk": "Деталь надійшла"},
    "push_vozilo_spremno": {"hr": "Vozilo spremno za tebe", "en": "Vehicle ready for you", "uk": "Транспорт готовий для тебе"},
    "push_vrati_alat_naslov": {"hr": "Vrati specijalni alat", "en": "Return the special tools", "uk": "Поверни спеціальний інструмент"},
    "push_vrati_alat": {
        "hr": "Za {min} min je kraj radnog vremena. Vrati u radionu: {popis}.",
        "en": "Working hours end in {min} min. Return to the workshop: {popis}.",
        "uk": "Робочий час закінчується через {min} хв. Поверни в майстерню: {popis}.",
    },
    # --- kamere radione ne daju sliku (radiona_kamere.py) — poslovođi, push i WhatsApp ---
    "push_kamere_stale_naslov": {"hr": "Kamere radione ne rade", "en": "Workshop cameras are down",
                                 "uk": "Камери майстерні не працюють"},
    "kamere_stale": {
        "hr": "Kamere u radioni ne daju sliku od {od}. Provjeri je li laptop u radioni upaljen i spojen na internet.",
        "en": "The workshop cameras have given no image since {od}. Check that the laptop in the workshop is on and connected to the internet.",
        "uk": "Камери в майстерні не дають зображення з {od}. Перевір, чи ноутбук у майстерні увімкнений і підключений до інтернету.",
    },
}


def normaliziraj(jezik: str | None) -> str:
    j = (jezik or "").strip().lower()[:5]
    return j if j in SVI_JEZICI else "hr"


def tekst(jezik: str | None, kljuc: str, **kw) -> str:
    """Poruka na jeziku korisnika; jezici bez prijevoda dobiju engleski, pa hrvatski."""
    j = normaliziraj(jezik)
    p = PORUKE[kljuc]
    s = p.get(j) or (p.get("en") if j != "hr" else None) or p["hr"]
    return s.format(**kw) if kw else s


def jezik_od(korisnik) -> str:
    return normaliziraj(getattr(korisnik, "jezik", None))
