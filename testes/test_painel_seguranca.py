"""O painel local só obedece a ele mesmo: outro site aberto no navegador não manda comando nem lê dados."""
import http.client
import json
import sys
import threading
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ))
from cortes.db import DB  # noqa: E402
from cortes.painel import servidor  # noqa: E402


@pytest.fixture
def porta(tmp_path):
    DB(tmp_path / "dados" / "agente.db").c.close()
    srv = servidor.servir(tmp_path, porta=0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield srv.server_address[1]
    srv.shutdown()
    srv.server_close()


def _pedir(porta, metodo="POST", caminho="/api/acao", host=None, origem=None, tipo="application/json"):
    c = http.client.HTTPConnection("127.0.0.1", porta, timeout=5)
    h = {"Host": host or f"localhost:{porta}"}
    if origem:
        h["Origin"] = origem
    corpo = None
    if metodo == "POST":
        h["Content-Type"] = tipo
        corpo = json.dumps({"acao": "producao", "ligado": False})
    c.request(metodo, caminho, body=corpo, headers=h)
    r = c.getresponse()
    r.read()
    c.close()
    return r.status


def test_o_proprio_painel_pode(porta):
    assert _pedir(porta, origem=f"http://localhost:{porta}") == 200
    assert _pedir(porta, host=f"127.0.0.1:{porta}", origem=f"http://127.0.0.1:{porta}") == 200


def test_outro_site_nao_pode(porta):
    assert _pedir(porta, origem="https://site-qualquer.example") == 403
    assert _pedir(porta, origem="null") == 403


def test_formulario_sem_json_nao_pode(porta):
    assert _pedir(porta, tipo="text/plain") == 403


def test_nome_de_host_estranho_nao_le_nem_escreve(porta):
    assert _pedir(porta, host="site-qualquer.example") == 403
    assert _pedir(porta, metodo="GET", caminho="/api/pedidos", host="site-qualquer.example") == 403
