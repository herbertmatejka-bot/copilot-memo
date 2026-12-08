"""ISIR (insolvenční rejstřík) – insolvency proceedings by IČO.

Uses the public SOAP service IsirWsCuzkService (verified 2026-12-08):
  POST https://isir.justice.cz:8443/isir_cuzk_ws/IsirWsCuzkService, operation getIsirWsCuzkData(ic=...)
  Empty result -> <stav><kodChyby>WS2</kodChyby>; other error codes (WS1, WS4, SQL1, SERVER1) or a
  network failure -> status "unknown" so the memo says the check could not be done.
"""
from __future__ import annotations

import json
import logging
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone

from cmc import config, http
from cmc.models import InsolvencyProceeding, IsirResult

log = logging.getLogger(__name__)

ENDPOINT = "https://isir.justice.cz:8443/isir_cuzk_ws/IsirWsCuzkService"

# druhStavKonkursu codes seen in ISIR -> Czech label for the memo
STATE_LABELS = {
    "KONKURS": "konkurs",
    "REORGANIZ": "reorganizace",
    "ODDLUZENI": "oddlužení",
    "UPADEK": "úpadek",
    "MORATORIUM": "moratorium",
    "NEVYRIZENA": "nevyřízená věc",
    "VYRIZENA": "vyřízená věc",
    "PRAVOMOCNA": "pravomocně skončená věc",
    "ODSKRTNUTA": "odškrtnutá věc",
    "OBZIVLA": "obživlá věc",
    "K-PO ZRUS": "konkurs po zrušení",
    "ZRUSENO VS": "zrušeno vrchním soudem",
    "MYLNY ZAP.": "mylný zápis",
}

_ENVELOPE = (
    '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
    'xmlns:typ="http://isirws.cca.cz/types/"><soapenv:Body><typ:getIsirWsCuzkDataRequest>'
    "<ic>{ico}</ic><maxPocetVysledku>100</maxPocetVysledku>"
    "</typ:getIsirWsCuzkDataRequest></soapenv:Body></soapenv:Envelope>"
)


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _date(text: str | None) -> date | None:
    if not text:
        return None
    return date.fromisoformat(text.strip().rstrip("Z")[:10])


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def parse_response(xml_text: str | bytes, checked_at: str | None = None) -> IsirResult:
    root = ET.fromstring(xml_text)
    proceedings: list[InsolvencyProceeding] = []
    error_code = error_text = None
    for el in root.iter():
        name = _local(el.tag)
        if name == "data":
            f = {_local(c.tag): (c.text or "").strip() for c in el}
            number = f"{f.get('cisloSenatu', '')} {f.get('druhVec', '')} {f.get('bcVec', '')}/{f.get('rocnik', '')}"
            court = f.get("nazevOrganizace")
            state = f.get("druhStavKonkursu") or None
            proceedings.append(
                InsolvencyProceeding(
                    file_number=f"{number.strip()} ({court})" if court else number.strip(),
                    status=STATE_LABELS.get(state, state) if state else None,
                    started=_date(f.get("datumPmZahajeniUpadku")),
                    ended=_date(f.get("datumPmUkonceniUpadku")),
                    url=f.get("urlDetailRizeni") or None,
                )
            )
        elif name == "kodChyby":
            error_code = (el.text or "").strip()
        elif name == "textChyby":
            error_text = (el.text or "").strip()
    if proceedings:
        return IsirResult(status="found", proceedings=proceedings, checked_at=checked_at)
    if error_code in (None, "WS2"):
        return IsirResult(status="none", checked_at=checked_at)
    return IsirResult(status="unknown", checked_at=checked_at,
                      note=f"ISIR vrátil chybu {error_code}: {error_text or ''}".strip())


def check(ico: str, *, refresh: bool = False) -> IsirResult:
    """Insolvency check for an IČO; never raises – failures return status="unknown"."""
    cache = config.company_cache_dir(ico) / "isir.json"
    if cache.exists() and not refresh:
        return IsirResult.model_validate_json(cache.read_text(encoding="utf-8"))
    try:
        resp = http.request(
            "POST", ENDPOINT,
            content=_ENVELOPE.format(ico=ico).encode("utf-8"),
            headers={"Content-Type": "text/xml; charset=utf-8", "SOAPAction": '""'},
        )
        resp.raise_for_status()
        result = parse_response(resp.content, checked_at=_now())
    except Exception as exc:  # network, HTTP or XML error – do not block the pipeline
        log.warning("ISIR check failed for %s: %s", ico, exc)
        return IsirResult(status="unknown", checked_at=_now(), note=f"ISIR nedostupný: {exc}")
    if result.status != "unknown":
        cache.write_text(result.model_dump_json(indent=1), encoding="utf-8")
    return result
