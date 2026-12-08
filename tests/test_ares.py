import json
from datetime import date
from pathlib import Path

import pytest

from cmc.sources import ares

FIX = Path(__file__).parent / "fixtures" / "ares"


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


@pytest.mark.parametrize("ico", ["45274649", "27082440", "05516269", "00006947", "25596641"])
def test_valid_ico(ico):
    assert ares.is_valid_ico(ico)


@pytest.mark.parametrize("ico", ["45274648", "1234567", "123456789", "abcdefgh", "", "27082441"])
def test_invalid_ico(ico):
    assert not ares.is_valid_ico(ico)


def test_normalize_ico_strips_spaces_and_pads():
    assert ares.normalize_ico(" 452 74 649 ") == "45274649"
    assert ares.normalize_ico("6947") == "00006947"


def test_check_digit_remainder_edge_cases():
    # remainder 0 -> check digit 1, remainder 1 -> check digit 0
    assert ares.check_digit("0000001") in range(10)
    for base in ["2559664", "4527464", "0551626"]:
        assert ares.is_valid_ico(base + str(ares.check_digit(base)))


def test_parse_profile_sro():
    p = ares.parse_profile(load("05516269_basic.json"), load("05516269_vr.json"))
    assert p.ico == "05516269"
    assert p.name == "Strojírny Prostějov s.r.o."
    assert p.legal_form == "s.r.o."
    assert p.founded == date(2016, 10, 27)
    assert p.address == "Kojetínská 3700/5, 79601 Prostějov"
    assert "28920" in p.nace and "00" not in p.nace
    assert all(n.isdigit() for n in p.nace)
    assert p.status == "AKTIVNI"
    # only current members, deduplicated, title-cased
    assert sorted(p.statutory) == sorted([
        "Rudolf Bochenek – jednatel",
        "Pavel Nápravník – jednatel",
        "Dušan Plch – jednatel",
    ])


def test_parse_profile_as():
    p = ares.parse_profile(load("27082440_basic.json"), load("27082440_vr.json"))
    assert p.legal_form == "a.s."
    assert p.name == "Alza.cz a.s."
    assert p.statutory, "a.s. must have board members"
    assert all(" – " in s for s in p.statutory)


def test_parse_profile_without_vr():
    p = ares.parse_profile(load("05516269_basic.json"), None)
    assert p.statutory == []
    assert p.status is None


def test_not_found_payload_detected():
    assert ares.is_not_found(load("notfound.json"))
    assert not ares.is_not_found(load("05516269_basic.json"))


def test_primary_nace_from_res():
    p = ares.parse_profile(load("05516269_basic.json"), load("05516269_vr.json"), load("05516269_res.json"))
    assert p.nace_primary == "28920"
    assert ares.parse_primary_nace(None) is None
