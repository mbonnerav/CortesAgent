"""Tira os segredos do config.yaml e coloca no .env (ver docs/decisoes/ADR-002).

Roda no próprio PC (scripts\\separar_segredos.bat). Pode rodar quantas vezes quiser:
- segredo que ainda está escrito no config.yaml vai para o .env e vira ${NOME} no config;
- chave que já está preenchida no .env nunca é sobrescrita;
- comentários e o resto do config.yaml ficam como estavam.
"""
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from cortes.config import ler_env  # noqa: E402

CABECALHO = ("# Segredos do Agente de Cortes. NUNCA vai para o Git.\n"
             "# Uma linha por chave: NOME=valor. Pode deixar vazio o que nao usa.\n")
PROVEDORES = {"freellmapi": "FREELLMAPI_KEY", "groq2": "GROQ2_API_KEY", "cerebras": "CEREBRAS_API_KEY",
              "gemini": "GEMINI_API_KEY", "openrouter": "OPENROUTER_API_KEY"}
NOMES = ["GROQ_API_KEY", "GROQ2_API_KEY", "FREELLMAPI_KEY", "CEREBRAS_API_KEY", "GEMINI_API_KEY",
         "OPENROUTER_API_KEY", "TIKTOK_SESSIONID"]


def _valor(cru: str) -> str:
    cru = cru.split(" #", 1)[0].strip()
    return cru.strip('"').strip("'")


def _trocar(txt: str, padrao: str, nome: str, achados: dict) -> str:
    """padrao tem 2 grupos: (prefixo até 'chave:') (valor até o fim da linha)."""
    def rep(m):
        v = _valor(m.group(2))
        if not v.startswith("${"):
            achados[nome] = v
        return f'{m.group(1)} "${{{nome}}}"'
    return re.sub(padrao, rep, txt, count=1, flags=re.M)


def separar(base) -> dict:
    base = Path(base)
    arq = base / "config.yaml"
    txt = arq.read_text(encoding="utf-8")
    achados = {}
    txt = _trocar(txt, r"^(groq_api_key:)[ \t]*(.*)$", "GROQ_API_KEY", achados)
    txt = _trocar(txt, r"^(  sessionid:)[ \t]*(.*)$", "TIKTOK_SESSIONID", achados)
    for prov, nome in PROVEDORES.items():
        bloco = r"(- nome: " + prov + r"\b[^\n]*\n(?:[ \t]+(?!chave:|- )[^\n]*\n)*?[ \t]+chave:)[ \t]*([^\n]*)"
        txt = _trocar(txt, bloco, nome, achados)

    env = ler_env(base / ".env")
    for nome in NOMES:
        if not env.get(nome):
            env[nome] = achados.get(nome, env.get(nome, ""))
    (base / ".env").write_text(CABECALHO + "".join(f"{n}={env.get(n, '')}\n" for n in NOMES), encoding="utf-8")
    (base / ".env.exemplo").write_text(
        CABECALHO + "# Copie para .env e preencha.\n" + "".join(f"{n}=\n" for n in NOMES), encoding="utf-8")
    arq.write_text(txt, encoding="utf-8")
    return {n: bool(env.get(n)) for n in NOMES}


if __name__ == "__main__":
    r = separar(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parents[1])
    for n, ok in r.items():
        print(f"{n:20} {'preenchida' if ok else 'vazia'}")
