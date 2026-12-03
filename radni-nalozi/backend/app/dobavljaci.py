"""Dobavljač na primci = POSTOJEĆI poslovni partner iz Aprossa (Toni 03.12.2026.).

AI s otpremnice pročita naziv kako piše na papiru („JEKLOTEHNA-TING", „Foerch",
„Keller & Kalmbach"), a u Aprossu je „JEKLOTEHNA TING d.o.o.", „FORCH d.o.o.",
„Keller&Kalmbach d.o.o.". Ovdje se pročitani naziv (i OIB ako ga ima) spoji s
pravim partnerom; ako pogodak nije jednoznačan, vraća None pa korisnik bira sam.
"""
from __future__ import annotations

import difflib
import re
import unicodedata

# Pravni oblici i sl. ne razlikuju firme — miču se prije usporedbe.
_PRAVNI = re.compile(
    r"\b(d\s*o\s*o|j\s*d\s*o\s*o|d\s*d|s\s*r\s*o|s\s*r\s*l|s\s*p\s*a|gmbh|mbh|kg|ag|ltd|"
    r"e\s*u|inh|co|obrt|vl|poslovnica)\b"
)


def norm(s: str | None) -> str:
    """Mala slova bez dijakritika, samo slova/brojke odvojeni razmakom
    („Förch d.o.o." → „forch d o o")."""
    t = unicodedata.normalize("NFKD", str(s or "")).replace("ß", "ss")
    t = "".join(c for c in t if not unicodedata.combining(c)).lower()
    return " ".join(re.sub(r"[^0-9a-z]+", " ", t).split())


def _tokeni(s: str | None) -> list[str]:
    t = _PRAVNI.sub(" ", norm(s))
    return t.split()


def _umlaut(s: str) -> str:
    # „Foerch" = „Förch" = „Forch"
    return s.replace("oe", "o").replace("ae", "a").replace("ue", "u")


def _oib(s) -> str:
    return re.sub(r"\D", "", str(s or ""))


def trazi_kljuc(q: str) -> str:
    """Ključ za pretragu tražilicom (bez kvačica, interpunkcije i razmaka)."""
    return _umlaut(norm(q).replace(" ", ""))


def odgovara_pretrazi(p: dict, q: str) -> bool:
    k = trazi_kljuc(q)
    if not k:
        return True
    return (k in _umlaut(norm(p.get("naziv")).replace(" ", ""))
            or k in _oib(p.get("oib")) and len(k) >= 3
            or k in _umlaut(norm(p.get("mjesto")).replace(" ", "")))


def najbolji_partner(partneri: list[dict], naziv: str | None, oib: str | None = None) -> dict | None:
    """Jednoznačan Apross partner za pročitani naziv/OIB, ili None."""
    o = _oib(oib)
    if len(o) >= 8:
        po_oibu = [p for p in partneri if _oib(p.get("oib")) == o]
        if len(po_oibu) == 1:
            return po_oibu[0]
    tok = _tokeni(naziv)
    if not tok:
        return None
    kljuc = _umlaut("".join(tok))
    bodovi: list[tuple[float, dict]] = []
    for p in partneri:
        pt = _tokeni(p.get("naziv"))
        if not pt:
            continue
        pk = _umlaut("".join(pt))
        if pk == kljuc:
            b = 100.0
        elif set(_umlaut(x) for x in tok) <= set(_umlaut(x) for x in pt) and _umlaut(tok[0]) == _umlaut(pt[0]):
            b = 90.0 - (len(pt) - len(tok))          # pročitano je dio punog naziva
        elif len(kljuc) >= 5 and (pk.startswith(kljuc) or kljuc.startswith(pk)):
            b = 80.0
        else:
            r = difflib.SequenceMatcher(None, kljuc, pk).ratio()
            if r < 0.86:
                continue
            b = 70.0 * r
        bodovi.append((b, p))
    if not bodovi:
        return None
    bodovi.sort(key=lambda x: -x[0])
    if len(bodovi) > 1 and bodovi[1][0] == bodovi[0][0] and bodovi[1][1].get("sifra") != bodovi[0][1].get("sifra"):
        return None   # npr. samo „CIAK" — više firmi jednako dobro → neka korisnik odabere
    return bodovi[0][1]


def partner_za(db, naziv: str | None, oib: str | None = None) -> dict | None:
    """Kao najbolji_partner, nad popisom partnera iz Aprossa (keš). None ako Apross nije povezan."""
    from . import aross
    from .routers.integracije import _partneri
    try:
        if not aross.konfigurirano(db):
            return None
        return najbolji_partner(_partneri(db), naziv, oib)
    except Exception:  # noqa: BLE001 — Apross nedostupan: korisnik bira ručno
        return None
