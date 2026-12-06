"""Catálogo de provedores gratuitos: o arquivo do projeto tem que carregar e estar completo."""
import re
import sys
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes.servicos.catalogo import carregar_catalogo, catalogo_velho  # noqa: E402


def test_catalogo_real_carrega():
    cat = carregar_catalogo()
    assert {"groq", "cerebras", "gemini", "openrouter"} <= set(cat)
    for nome, p in cat.items():
        assert p.nome == nome
        assert p.url.startswith("https://"), nome
        assert re.fullmatch(r"[A-Z][A-Z0-9_]*_API_KEY", p.env), nome
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", p.verificado_em), nome
        assert p.link_chave.startswith("https://"), nome


def test_catalogo_velho_lista_so_os_vencidos(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text("""
novo: {url: "https://a.example/v1", env: A_API_KEY, link_chave: "https://a.example", verificado_em: "2026-12-01"}
velho: {url: "https://b.example/v1", env: B_API_KEY, link_chave: "https://b.example", verificado_em: "2026-08-01"}
""", encoding="utf-8")
    cat = carregar_catalogo(f)
    assert catalogo_velho(cat, "2026-12-06") == ["velho"]


def test_provedor_sem_campo_obrigatorio_da_erro_claro(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text('quebrado: {env: X_API_KEY, link_chave: "https://x", verificado_em: "2026-12-01"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="quebrado"):
        carregar_catalogo(f)


def test_campos_opcionais_tem_padrao(tmp_path):
    f = tmp_path / "c.yaml"
    f.write_text('p: {url: "https://p.example/v1", env: P_API_KEY, link_chave: "https://p", verificado_em: "2026-12-01"}\n',
                 encoding="utf-8")
    p = carregar_catalogo(f)["p"]
    assert p.gratis_regex is None and p.modelos_fixos == () and p.limites == {} and p.max_modelos == 6
