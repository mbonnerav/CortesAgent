import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.servicos.cota import pausa_apos_limite, pausa_preventiva, segundos  # noqa: E402

AGORA = 1000.0


@pytest.mark.parametrize("txt,esperado", [("7.66s", 7.66), ("2m59.56s", 179.56), ("1h2m3s", 3723.0),
                                          ("450ms", 0.45), ("30", 30.0)])
def test_segundos_formatos(txt, esperado):
    assert segundos(txt) == pytest.approx(esperado)


@pytest.mark.parametrize("txt", [None, "", "abc"])
def test_segundos_invalido(txt):
    assert segundos(txt) is None


def test_pausa_respeita_retry_after_longo():
    assert pausa_apos_limite({"retry-after": "7200"}, AGORA) == AGORA + 7200


def test_pausa_usa_o_maior():
    assert pausa_apos_limite({"retry-after": "5", "x-ratelimit-reset-tokens": "2m"}, AGORA) == AGORA + 120


def test_pausa_padrao_e_limites():
    assert pausa_apos_limite({}, AGORA) == AGORA + 60
    assert pausa_apos_limite({"retry-after": "1"}, AGORA) == AGORA + 10
    assert pausa_apos_limite({"retry-after": "999999"}, AGORA) == AGORA + 86400


def test_preventiva_tokens():
    h = {"x-ratelimit-remaining-tokens": "500", "x-ratelimit-reset-tokens": "30s"}
    assert pausa_preventiva(h, AGORA, 3000) == AGORA + 30


def test_preventiva_requests():
    h = {"x-ratelimit-remaining-requests": "0", "x-ratelimit-reset-requests": "1m"}
    assert pausa_preventiva(h, AGORA, 3000) == AGORA + 60


def test_preventiva_folga():
    assert pausa_preventiva({"x-ratelimit-remaining-tokens": "90000"}, AGORA, 3000) is None


def test_headers_maiusculos():
    assert pausa_apos_limite({"Retry-After": "300"}, AGORA) == AGORA + 300
    h = {"X-RateLimit-Remaining-Tokens": "10", "X-RateLimit-Reset-Tokens": "5s"}
    assert pausa_preventiva(h, AGORA, 3000) == AGORA + 5
