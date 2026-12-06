"""Carregador único da configuração do agente.

config.yaml guarda o COMPORTAMENTO (horários, durações, temas...) e pode ir para o Git.
.env guarda os SEGREDOS (chaves de API, sessionid) e nunca vai para o Git.

No config.yaml, um segredo aparece como ${NOME}; aqui ele é trocado pelo valor do .env.
Prioridade: variável de ambiente do Windows > .env > vazio.
Veja docs/decisoes/ADR-002-segredos-fora-do-codigo.md.
"""
import os
import re
from pathlib import Path

import yaml

_PLACEHOLDER = re.compile(r"\$\{([A-Z0-9_]+)\}")


class ConfigInvalida(SystemExit):
    pass


def ler_env(arquivo: Path) -> dict:
    """Lê linhas NOME=valor. Aceita BOM e CRLF do Bloco de Notas, comentários (#) e aspas."""
    valores = {}
    if not arquivo.exists():
        return valores
    for linha in arquivo.read_text(encoding="utf-8-sig").splitlines():
        linha = linha.strip()
        if not linha or linha.startswith("#") or "=" not in linha:
            continue
        nome, valor = linha.split("=", 1)
        valores[nome.strip()] = valor.strip().strip('"').strip("'")
    return valores


def chaves_do_ambiente(base) -> dict:
    """Tudo que está no .env, com as variáveis de ambiente do Windows por cima (mesma prioridade do config)."""
    env = ler_env(Path(base) / ".env")
    env.update({k: v for k, v in os.environ.items() if k in env or k.endswith("_API_KEY") or "_API_KEY_" in k})
    return env


def _expandir(valor, env: dict):
    if isinstance(valor, str):
        return _PLACEHOLDER.sub(lambda m: os.environ.get(m.group(1), env.get(m.group(1), "")), valor)
    if isinstance(valor, dict):
        return {k: _expandir(v, env) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_expandir(v, env) for v in valor]
    return valor


def carregar(base) -> dict:
    base = Path(base)
    cfg = yaml.safe_load((base / "config.yaml").read_text(encoding="utf-8")) or {}
    return _expandir(cfg, ler_env(base / ".env"))


def validar(cfg: dict) -> None:
    chave = str(cfg.get("groq_api_key") or "")
    if not chave.strip() or "COLE" in chave:
        raise ConfigInvalida("Falta GROQ_API_KEY no .env (copie .env.exemplo para .env e cole a chave)")
