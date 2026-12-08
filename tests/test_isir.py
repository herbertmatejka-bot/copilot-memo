from datetime import date
from pathlib import Path

from cmc.sources import isir

FIX = Path(__file__).parent / "fixtures" / "isir"


def test_no_proceedings():
    r = isir.parse_response((FIX / "05516269.xml").read_bytes())
    assert r.status == "none" and r.proceedings == []


def test_found_proceeding():
    r = isir.parse_response((FIX / "26863154.xml").read_bytes())
    assert r.status == "found"
    p = r.proceedings[0]
    assert p.file_number == "25 INS 10525/2016 (Krajský soud v Ostravě)"
    assert p.status == "reorganizace"
    assert p.started == date(2016, 5, 9)
    assert p.ended is None
    assert p.url.startswith("https://isir.justice.cz/")


def test_service_error_is_unknown():
    xml = ('<?xml version="1.0"?><soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/">'
           '<soap:Body><ns2:getIsirWsCuzkDataResponse xmlns:ns2="http://isirws.cca.cz/types/"><stav>'
           '<kodChyby>SQL1</kodChyby><textChyby>Chyba databáze</textChyby></stav>'
           '</ns2:getIsirWsCuzkDataResponse></soap:Body></soap:Envelope>')
    r = isir.parse_response(xml)
    assert r.status == "unknown" and "SQL1" in r.note
