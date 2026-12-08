"""ARES (Administrativní registr ekonomických subjektů) – company profile and statutory body.

Endpoints (verified 2026-12-08):
  basic:  GET {BASE}/ekonomicke-subjekty/{ico}      – name, legal form, address, NACE, founding date
  VR:     GET {BASE}/ekonomicke-subjekty-vr/{ico}   – commercial-register record incl. statutory bodies
  RES:    GET {BASE}/ekonomicke-subjekty-res/{ico}  – statistical register: primary NACE, staff category
Unknown IČO returns HTTP 404 with {"kod": "NENALEZENO", ...}.
"""
from __future__ import annotations

import json
import re
from datetime import date
from typing import Any

from cmc import config, http
from cmc.models import CompanyProfile

BASE = "https://ares.gov.cz/ekonomicke-subjekty-v-be/rest"

# ČSÚ codebook of legal forms (subset relevant for corporate lending)
LEGAL_FORMS = {
    "111": "v.o.s.",
    "112": "s.r.o.",
    "113": "k.s.",
    "121": "a.s.",
    "205": "družstvo",
    "117": "nadace",
    "141": "obecně prospěšná společnost",
    "301": "státní podnik",
    "325": "příspěvková organizace",
    "706": "spolek",
    "932": "evropská společnost (SE)",
}

_WEIGHTS = [8, 7, 6, 5, 4, 3, 2]


class InvalidIco(ValueError):
    pass


class CompanyNotFound(LookupError):
    pass


# --- IČO -------------------------------------------------------------------------------------


def normalize_ico(raw: str) -> str:
    digits = re.sub(r"\s+", "", raw or "")
    return digits.zfill(8) if digits.isdigit() and len(digits) <= 8 else digits


def check_digit(first7: str) -> int:
    s = sum(int(d) * w for d, w in zip(first7, _WEIGHTS))
    return (11 - s % 11) % 10


def is_valid_ico(ico: str) -> bool:
    if not (isinstance(ico, str) and len(ico) == 8 and ico.isdigit()):
        return False
    return check_digit(ico[:7]) == int(ico[7])


# --- Parsing ---------------------------------------------------------------------------------


def is_not_found(payload: dict[str, Any]) -> bool:
    return payload.get("kod") == "NENALEZENO" or "ico" not in payload and "kod" in payload


def _name_case(s: str) -> str:
    # ARES stores names upper-case ("PAVEL NÁPRAVNÍK"); keep particles like "von" readable.
    return " ".join(w.capitalize() if w.isupper() else w for w in s.split())


def _member_label(member: dict[str, Any], organ_name: str) -> str | None:
    fo = member.get("fyzickaOsoba")
    po = member.get("pravnickaOsoba")
    if fo:
        name = " ".join(x for x in (fo.get("jmeno"), fo.get("prijmeni")) if x)
        name = _name_case(name)
    elif po:
        name = po.get("obchodniJmeno") or ""
    else:
        return None
    if not name:
        return None
    func = ((member.get("clenstvi") or {}).get("funkce") or {}).get("nazev")
    if not func:
        func = "prokurista" if organ_name.lower().startswith("prokura") else member.get("nazevAngazma", "")
    return f"{name} – {func.strip().lower()}"


def parse_statutory(vr: dict[str, Any]) -> tuple[list[str], str | None]:
    records = vr.get("zaznamy") or []
    if not records:
        return [], None
    rec = next((r for r in records if r.get("primarniZaznam")), records[0])
    labels: list[str] = []
    for organ in rec.get("statutarniOrgany") or []:
        if organ.get("datumVymazu"):
            continue
        organ_name = organ.get("nazevOrganu", "")
        for member in organ.get("clenoveOrganu") or []:
            if member.get("datumVymazu"):
                continue
            label = _member_label(member, organ_name)
            if label and label not in labels:
                labels.append(label)
    return labels, rec.get("stavSubjektu")


def parse_primary_nace(res: dict[str, Any] | None) -> str | None:
    records = (res or {}).get("zaznamy") or []
    if not records:
        return None
    rec = next((r for r in records if r.get("primarniZaznam")), records[0])
    code = rec.get("czNacePrevazujici2008") or rec.get("czNacePrevazujici")
    return code if code and code.isdigit() else None


def parse_profile(basic: dict[str, Any], vr: dict[str, Any] | None,
                  res: dict[str, Any] | None = None) -> CompanyProfile:
    code = basic.get("pravniForma") or ""
    founded = basic.get("datumVzniku")
    nace: list[str] = []
    for n in basic.get("czNace2008") or basic.get("czNace") or []:
        if n.isdigit() and n != "00" and n not in nace:
            nace.append(n)
    statutory, status = parse_statutory(vr) if vr else ([], None)
    return CompanyProfile(
        ico=basic["ico"],
        name=basic.get("obchodniJmeno", ""),
        legal_form=LEGAL_FORMS.get(code, f"právní forma {code}" if code else "neuvedeno"),
        founded=date.fromisoformat(founded) if founded else None,
        address=(basic.get("sidlo") or {}).get("textovaAdresa", ""),
        nace=nace,
        nace_primary=parse_primary_nace(res),
        statutory=statutory,
        status=status,
    )


# --- Fetching --------------------------------------------------------------------------------


def _get_json(url: str) -> dict[str, Any] | None:
    resp = http.request("GET", url, headers={"Accept": "application/json"})
    if resp.status_code == 404:
        return None
    resp.raise_for_status()
    return resp.json()


def fetch_raw(ico: str, *, refresh: bool = False) -> dict[str, Any]:
    """Return {"basic": ..., "vr": ... | None}, cached in data/cache/{ico}/ares.json."""
    ico = normalize_ico(ico)
    if not is_valid_ico(ico):
        raise InvalidIco(f"Neplatné IČO: {ico!r}")
    path = config.company_cache_dir(ico) / "ares.json"
    if path.exists() and not refresh:
        raw = json.loads(path.read_text(encoding="utf-8"))
        if "res" not in raw:  # caches from before RES was used
            raw["res"] = _get_json(f"{BASE}/ekonomicke-subjekty-res/{ico}")
            path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
        return raw
    basic = _get_json(f"{BASE}/ekonomicke-subjekty/{ico}")
    if basic is None or is_not_found(basic):
        raise CompanyNotFound(f"IČO {ico} nebylo v ARES nalezeno")
    vr = _get_json(f"{BASE}/ekonomicke-subjekty-vr/{ico}")
    res = _get_json(f"{BASE}/ekonomicke-subjekty-res/{ico}")
    raw = {"basic": basic, "vr": vr, "res": res}
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return raw


def get_profile(ico: str, *, refresh: bool = False) -> CompanyProfile:
    raw = fetch_raw(ico, refresh=refresh)
    return parse_profile(raw["basic"], raw["vr"], raw.get("res"))
