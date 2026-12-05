"""Lê o que o provedor de IA diz sobre a cota (cabeçalhos HTTP) e decide até quando pausar.

Groq, Cerebras, OpenRouter e outros mandam em cada resposta:
  x-ratelimit-remaining-tokens / -requests  → quanto ainda resta
  x-ratelimit-reset-tokens / -requests      → em quanto tempo zera ("7.66s", "2m59s", "1h2m")
  retry-after                               → (no erro 429) quantos segundos esperar
"""
import re

_PARTE = re.compile(r"(\d+(?:\.\d+)?)(ms|h|m|s)")
_MULT = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}
PAUSA_PADRAO = 60
PAUSA_MIN = 10
PAUSA_MAX = 86400


def segundos(txt):
    if txt is None:
        return None
    txt = str(txt).strip().lower()
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError:
        pass
    partes = _PARTE.findall(txt)
    if not partes or "".join(n + u for n, u in partes) != txt.replace(" ", ""):
        return None
    return sum(float(n) * _MULT[u] for n, u in partes)


def _h(headers):
    return {str(k).lower(): v for k, v in (headers or {}).items()}


def pausa_apos_limite(headers, agora):
    h = _h(headers)
    vals = [segundos(h.get(k)) for k in ("retry-after", "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens")]
    vals = [v for v in vals if v is not None]
    espera = max(vals) if vals else PAUSA_PADRAO
    return agora + min(max(espera, PAUSA_MIN), PAUSA_MAX)


def _int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


def pausa_preventiva(headers, agora, reserva_tokens):
    h = _h(headers)
    req = _int(h.get("x-ratelimit-remaining-requests"))
    if req is not None and req <= 0:
        return agora + (segundos(h.get("x-ratelimit-reset-requests")) or PAUSA_PADRAO)
    tok = _int(h.get("x-ratelimit-remaining-tokens"))
    if tok is not None and tok < reserva_tokens:
        return agora + (segundos(h.get("x-ratelimit-reset-tokens")) or PAUSA_PADRAO)
    return None
