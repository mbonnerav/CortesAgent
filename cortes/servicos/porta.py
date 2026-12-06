"""Porta única de IA: servidor HTTP local com a interface da OpenAI e uma chave só.

  POST /v1/chat/completions   {"model": "auto" | "auto:forte" | "<provedor:modelo>" | "<id do modelo>", "messages": [...]}
  GET  /v1/models

Só atende o próprio PC (Host local), só com `Authorization: Bearer <chave única>`, sem streaming.
Quem responde é o mesmo `LLM` que o agente usa (rodízio, limites, pausas): esta porta é só mais uma entrada.
Nenhuma chave de provedor sai daqui, nem em resposta, nem em erro.
Regras completas: docs/etapas/porta-unica-ia.md
"""
import hmac
import json
import logging
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from cortes.servicos.llm import IAEsgotada, ModeloDesconhecido, PedidoGrande

log = logging.getLogger("porta")

PORTA = 8767
MAX_CORPO = 1_000_000
HOSTS_LOCAIS = {"localhost", "127.0.0.1", "::1"}
MODELOS_ESPECIAIS = ("auto", "auto:forte")


def _montar_pedido(msgs):
    """mensagens OpenAI -> (sistema, usuario). A porta não guarda conversa: o histórico vira texto do pedido."""
    sistema = "\n".join(m["content"] for m in msgs if m["role"] == "system")
    resto = [m for m in msgs if m["role"] != "system"]
    if len(resto) == 1:
        return sistema, resto[0]["content"]
    return sistema, "\n".join(f"{m['role']}: {m['content']}" for m in resto)


def _mensagens_validas(msgs):
    return (isinstance(msgs, list) and msgs and
            all(isinstance(m, dict) and isinstance(m.get("role"), str) and isinstance(m.get("content"), str)
                for m in msgs) and any(m["role"] != "system" for m in msgs))


def servir(llm, chave: str, porta: int = PORTA, host: str = "127.0.0.1") -> ThreadingHTTPServer:
    chave_b = chave.encode("utf-8")

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _json(self, codigo, obj, extra=None):
            corpo = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            for k, v in (extra or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(corpo)

        def _erro(self, codigo, msg, tipo="invalid_request_error", extra=None):
            self._json(codigo, {"error": {"message": msg, "type": tipo}}, extra)

        def _liberado(self):
            """Host local + chave certa. Devolve False (já respondeu) se não passar."""
            if urlparse("//" + (self.headers.get("Host") or "")).hostname not in HOSTS_LOCAIS:
                self._erro(403, "acesso negado", "permission_error")
                return False
            auth = self.headers.get("Authorization") or ""
            if not auth.startswith("Bearer ") or not hmac.compare_digest(auth[7:].strip().encode("utf-8"), chave_b):
                self._erro(401, "chave inválida ou ausente", "authentication_error")
                return False
            return True

        def do_GET(self):
            if not self._liberado():
                return
            if urlparse(self.path).path != "/v1/models":
                return self._erro(404, "não encontrado")
            ids = list(MODELOS_ESPECIAIS) + [f"{v['prov']}:{v['modelo']}" for v in llm.vagas()]
            self._json(200, {"object": "list", "data": [{"id": i, "object": "model", "owned_by": "mbtake"} for i in ids]})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0)
            if n > MAX_CORPO:
                self.close_connection = True
                restante = min(n, 8 * MAX_CORPO)       # esvazia o que dá, para o cliente conseguir ler a resposta
                while restante > 0:
                    pedaco = self.rfile.read(min(65536, restante))
                    if not pedaco:
                        break
                    restante -= len(pedaco)
                return self._erro(413, "pedido grande demais")
            bruto = self.rfile.read(n) if n else b""
            if not self._liberado():
                return
            if urlparse(self.path).path != "/v1/chat/completions":
                return self._erro(404, "não encontrado")
            try:
                d = json.loads(bruto or b"null")
            except ValueError:
                return self._erro(400, "JSON inválido")
            if not isinstance(d, dict) or not _mensagens_validas(d.get("messages")):
                return self._erro(400, "'messages' deve ser uma lista de {role, content} com texto")
            if d.get("stream"):
                return self._erro(400, "stream não suportado nesta versão")
            modelo = str(d.get("model") or "auto")
            json_mode = isinstance(d.get("response_format"), dict) and d["response_format"].get("type") == "json_object"
            try:
                temp = float(d.get("temperature", 0.4))
            except (TypeError, ValueError):
                return self._erro(400, "'temperature' deve ser um número")
            sistema, usuario = _montar_pedido(d["messages"])
            try:
                r = llm.chat_json(sistema, usuario, temp=temp, nivel="forte" if modelo == "auto:forte" else "qualquer",
                                  modelo=None if modelo in MODELOS_ESPECIAIS else modelo, json_mode=json_mode)
            except IAEsgotada as e:
                espera = max(1, int(e.livre_em - time.time()))
                return self._erro(503, "todas as IAs estão no limite agora", "overloaded_error", {"Retry-After": str(espera)})
            except PedidoGrande as e:
                return self._erro(413, str(e))
            except ModeloDesconhecido as e:
                return self._erro(404, str(e), "not_found_error")
            except Exception as e:  # nunca mostra o texto do erro: pode ter endereço ou chave
                log.warning("Erro na porta de IA: %s", type(e).__name__)
                return self._erro(502, "erro ao falar com a IA", "api_error")
            texto = json.dumps(r.dados, ensure_ascii=False) if json_mode else r.dados.get("texto", "")
            self._json(200, {"id": "chatcmpl-" + uuid.uuid4().hex[:24], "object": "chat.completion",
                             "created": int(time.time()), "model": r.modelo,
                             "choices": [{"index": 0, "message": {"role": "assistant", "content": texto},
                                          "finish_reason": "stop"}],
                             "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}},
                       {"X-Modelo-Usado": r.modelo})

    return ThreadingHTTPServer((host, porta), H)
