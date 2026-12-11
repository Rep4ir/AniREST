"""Detección de retos: encabezados, firmas del cuerpo y fixture real."""

from pathlib import Path

import pytest

from app.transport.antibot import is_challenge

FIXTURE = (
    Path(__file__).parent / "fixtures" / "cloudflare" / "animelatinohd-challenge.html"
)

CHALLENGE_BODY = (
    b"<!DOCTYPE html><html><head><title>Just a moment...</title></head>"
    b"<body><script>window._cf_chl_opt={cvId:'3'}</script></body></html>"
)


def test_cf_mitigated_header_is_decisive() -> None:
    assert is_challenge(200, {"cf-mitigated": "challenge"}, b"<html>ok</html>")


def test_managed_challenge_header_case_insensitive() -> None:
    assert is_challenge(403, {"CF-Mitigated": "Managed_Challenge"}, b"")


def test_status_with_marker_is_challenge() -> None:
    assert is_challenge(403, {}, CHALLENGE_BODY)
    assert is_challenge(
        503, {"server": "cloudflare"}, b"<title>Just a moment...</title>"
    )
    assert is_challenge(429, {}, b"<p>Enable JavaScript and cookies to continue</p>")


def test_plain_forbidden_is_not_challenge() -> None:
    assert not is_challenge(403, {"server": "cloudflare"}, b"<h1>Forbidden</h1>")


def test_normal_page_is_not_challenge() -> None:
    assert not is_challenge(200, {"server": "cloudflare"}, b"<html>Hola</html>")


def test_status_outside_block_list_is_not_challenge() -> None:
    assert not is_challenge(404, {}, CHALLENGE_BODY)
    assert not is_challenge(500, {}, b"Just a moment...")


def test_empty_body() -> None:
    assert not is_challenge(403, {}, b"")


@pytest.mark.skipif(not FIXTURE.exists(), reason="falta la fixture real de Cloudflare")
def test_real_challenge_fixture() -> None:
    body = FIXTURE.read_bytes()
    assert is_challenge(403, {}, body)
