# CLAUDE.md — Bravel-agent

<!-- oblak-blok -->
## Radiš u oblaku? (claude.ai/code s mobitela — Tonijevo računalo je možda ugašeno)
1. **Prvo** pozovi Moj_mozak MCP alat `pravila_rada` — Tonijeva globalna pravila i zajedničko znanje
   (lokalni `~/.claude/CLAUDE.md` ovdje ne postoji) — i drži ih se (hrvatski, kratki odgovori, radi sve sam).
2. Zatim `gdje_smo_stali` za projekt „bravel-agent (Telegram bot)” ili „Radni nalozi” (mapa radni-nalozi/).
3. Na kraju stvarnog posla `zapisi_projekt` (umjesto lokalne skripte zapisi_projekt.py).
Lokalne putanje (`C:\…`, OneDrive/SharePoint mapa, Excel COM, Chrome) u oblaku ne postoje — SharePoint preko
konektora Microsoft 365; što traži računalo zapiši kao sljedeći korak.
<!-- oblak-blok -->

## Živa provjera portala BEZ Tonijeve lozinke (Toni 09.12.2026.: „nemoj mene čekati prijavu")
Nikad ne traži od Tonija prijavu za provjeru Radnih naloga. Na računalu:
`"C:\Dev\flota-os\backend\.venv\Scripts\python.exe" "C:\Users\Korisnik\Bravel d.o.o\Tendenza Nova - Dokumenti\Moj mozak\moj-mozak\scripts\prijava_portal.py" rn --stranica /plan`
→ Playwright se prijavi (račun `nocni-test`, SAMO ČITANJE — server odbija svaku izmjenu) i ispiše tekst
stranice / spremi sliku. `--chrome` ispiše JS redak za Claude in Chrome (kratki read-only token).
Ključ: Ed25519 privatni u Windows trezoru `bravel-rn-claude`, javni u `routers/nocni_test.py`
(`POST /api/auth/claude-provjera`). U oblaku: GitHub Action s OIDC (`rn-nocni-test.yml`). Za IZMJENE
podataka i dalje treba pravi korisnik — ovo je samo za gledanje.

## Radni nalozi — Plan radione: automatika samo PREDLAŽE (Toni 25.11.2026.)
Raspored u Plan → Radnici, kakav slože poslovođe, automatika NE smije mijenjati. To vrijedi za
`auto_popuni`, `auto_slanje`, nove pozadinske petlje i jednokratne migracije: ne dodjeljuju, ne miču i ne
preslaguju dodijeljene zadatke (`zadaci.radnici`, `red_ruc`). Smiju samo postaviti 💡 prijedlog
(`zadaci.prijedlog_radnik_id`). Poslovođa ga prihvaća ✓, odbija ✕ ili povlači drugom (`/api/plan/prijedlog/…`).
Promjena dodjela izvan toga je dopuštena samo na Tonijevu izričitu naredbu.

