"""Tudo que o painel MUDA. Cada ação devolve {"ok": True, "msg": "..."} ou {"ok": False, "erro": "..."}.

O agente lê esses sinais no próximo ciclo (até 1 min): estado no banco (tabela estado), config.yaml,
ou o arquivo REINICIAR.flag. Nada aqui chama o TikTok ou a IA direto.
"""
import json
import shutil
import sqlite3
import time
from pathlib import Path

from cortes import config
from cortes.painel import config_editor
from cortes.servicos import saude
from cortes.servicos.catalogo import carregar_catalogo


class Acoes:
    def __init__(self, base):
        self.base = Path(base)
        self.db = self.base / "dados" / "agente.db"
        self.testador = saude.testar_chave        # trocável nos testes (sem rede)

    def _x(self, sql, *a):
        con = sqlite3.connect(self.db, timeout=10)
        try:
            cur = con.execute(sql, a)
            con.commit()
            return cur.rowcount
        finally:
            con.close()

    def _q(self, sql, *a):
        con = sqlite3.connect(self.db, timeout=10)
        con.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in con.execute(sql, a).fetchall()]
        finally:
            con.close()

    def _set(self, k, v):
        self._x("INSERT OR REPLACE INTO estado VALUES(?,?)", k, json.dumps(v))

    def _get(self, k, padrao=None):
        r = self._q("SELECT valor FROM estado WHERE chave=?", k)
        return json.loads(r[0]["valor"]) if r else padrao

    def executar(self, d):
        nome = d.get("acao")
        f = getattr(self, "a_" + str(nome), None)
        if not f:
            return {"ok": False, "erro": f"ação desconhecida: {nome}"}
        try:
            return f(d) or {"ok": True}
        except config_editor.ErroConfig as e:
            return {"ok": False, "erro": str(e)}

    # ---------------------------------------------------------------- controles do topo
    def a_producao(self, d):
        self._set("pausar_producao", not bool(d.get("ligado")))
        return {"ok": True, "msg": "Produção ligada" if d.get("ligado") else "Produção pausada (a fila continua postando)"}

    def a_postagem(self, d):
        self._set("pausar_postagem", not bool(d.get("ligado")))
        return {"ok": True, "msg": "Postagem ligada" if d.get("ligado") else "Postagem pausada"}

    def a_postar_agora(self, d):
        i = d.get("id") or (self._q("SELECT id FROM cortes WHERE status='fila' ORDER BY nota DESC, criado LIMIT 1")
                            or [{}])[0].get("id")
        if not i:
            return {"ok": False, "erro": "Fila vazia"}
        self._x("UPDATE cortes SET status='fila' WHERE id=? AND status='revisao'", i)
        self._set("postagem_espera_ate", 0)
        self._set("postar_agora", i)
        return {"ok": True, "msg": "O agente posta em até 1 minuto"}

    def a_reiniciar(self, d):
        (self.base / "REINICIAR.flag").write_text("painel", encoding="utf-8")
        return {"ok": True, "msg": "O agente reinicia ao terminar o que está fazendo"}

    # ---------------------------------------------------------------- fila
    def a_aprovar(self, d):
        self._x("UPDATE cortes SET status='fila' WHERE id=? AND status='revisao'", d.get("id"))
        return {"ok": True, "msg": "Aprovado"}

    def a_aprovar_todos(self, d):
        n = self._x("UPDATE cortes SET status='fila' WHERE status='revisao'")
        return {"ok": True, "msg": f"{n} aprovado(s)"}

    def a_foi_postado(self, d):
        n = self._x("UPDATE cortes SET status='confirmado' WHERE id=? AND status='verificar'", d.get("id"))
        if not n:
            return {"ok": False, "erro": "Esse corte não está esperando verificação"}
        return {"ok": True, "msg": "Marcado como postado"}

    def a_voltar_fila(self, d):
        """De 'verificar' (não foi ao ar) ou 'falhou' (tentar de novo)."""
        n = self._x("UPDATE cortes SET status='fila', postado=NULL, tentativas=0, erro=NULL "
                    "WHERE id=? AND status IN ('verificar','falhou')", d.get("id"))
        if not n:
            return {"ok": False, "erro": "Esse corte não pode voltar para a fila"}
        self._set("postagem_falhas_seguidas", 0)
        self._set("postagem_espera_ate", 0)
        return {"ok": True, "msg": "Voltou para a fila"}

    def a_priorizar(self, d):
        self._x("UPDATE cortes SET nota=99 WHERE id=?", d.get("id"))
        return {"ok": True, "msg": "Vai ser o próximo a postar"}

    def a_descartar(self, d):
        i = d.get("id")
        r = self._q("SELECT arquivo FROM cortes WHERE id=?", i)
        if r and r[0]["arquivo"]:
            dest = self.base / "descartados"
            dest.mkdir(exist_ok=True)
            for f in (Path(r[0]["arquivo"]), Path(r[0]["arquivo"]).with_suffix(".txt")):
                if f.exists():
                    shutil.move(str(f), dest / f.name)
        self._x("UPDATE cortes SET status='descartado', postado=NULL WHERE id=?", i)
        return {"ok": True, "msg": "Descartado"}

    def a_editar(self, d):
        i = d.get("id")
        if "titulo" in d:
            self._x("UPDATE cortes SET titulo=? WHERE id=?", str(d["titulo"])[:120], i)
        if "legenda" in d:
            leg = str(d["legenda"])
            self._x("UPDATE cortes SET legenda=? WHERE id=?", leg, i)
            r = self._q("SELECT arquivo FROM cortes WHERE id=?", i)
            if r and r[0]["arquivo"] and Path(r[0]["arquivo"]).with_suffix(".txt").parent.exists():
                Path(r[0]["arquivo"]).with_suffix(".txt").write_text(leg, encoding="utf-8")
        return {"ok": True, "msg": "Salvo"}

    def a_cortar_link(self, d):
        url = (d.get("url") or "").strip()
        if not url:
            return {"ok": False, "erro": "Cole um link do YouTube ou um texto de busca."}

        def num(v):
            try:
                return float(str(v).replace(",", ".")) if str(v or "").strip() else None
            except ValueError:
                return None
        lst = self._get("pedidos_corte", []) or []
        lst.append({"id": int(time.time() * 1000), "url": url, "inicio": num(d.get("inicio")), "fim": num(d.get("fim")),
                    "postar": bool(d.get("postar", True)), "status": "aguardando", "msg": "", "criado": time.time()})
        self._set("pedidos_corte", lst[-30:])
        return {"ok": True, "msg": "Pedido enviado. O agente corta no próximo ciclo."}

    def a_gerar_partes(self, d):
        i = int(d.get("id") or 0)
        ate = max(2, min(5, int(d.get("ate") or 3)))
        if not self._q("SELECT 1 FROM cortes WHERE id=? AND COALESCE(parte,1)=1 AND serie IS NOT NULL", i):
            return {"ok": False, "erro": "Esse corte não é a Parte 1 de uma série"}
        lst = self._get("pedidos_partes", []) or []
        if any(p["corte"] == i and p["status"] in ("aguardando", "processando") for p in lst):
            return {"ok": False, "erro": "Já pedido — o agente está fazendo"}
        lst.append({"id": int(time.time() * 1000), "corte": i, "ate": ate, "status": "aguardando", "msg": ""})
        self._set("pedidos_partes", lst[-20:])
        return {"ok": True, "msg": f"O agente vai fazer as partes 2 a {ate} (cerca de 10 min cada)"}

    # ---------------------------------------------------------------- assuntos
    def a_tema_ativo(self, d):
        lig = bool(d.get("ligado"))
        self._x("UPDATE temas SET ativo=?, motivo_inativo=? WHERE id=?", 1 if lig else 0,
                None if lig else "desativado no painel", d.get("id"))
        if lig:  # reativar também tira do descanso por falta de vídeo
            nome = (self._q("SELECT nome FROM temas WHERE id=?", d.get("id")) or [{}])[0].get("nome")
            arq = self.base / "dados" / "fontes_falhas.json"
            try:
                st = json.loads(arq.read_text(encoding="utf-8"))
            except Exception:
                st = {}
            if nome and st.pop(f"youtube:{nome}", None) is not None:
                arq.write_text(json.dumps(st, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"ok": True, "msg": "Tema ligado" if lig else "Tema desligado"}

    def a_tema_add(self, d):
        nome = (d.get("nome") or "").strip()
        if not nome:
            return {"ok": False, "erro": "Escreva o tema (ex.: GTA 6 bug engraçado)"}
        self._x("INSERT OR IGNORE INTO temas(nome,tipo,criado) VALUES(?,?,?)", nome, "manual", time.time())
        self._x("UPDATE temas SET ativo=1, motivo_inativo=NULL WHERE nome=?", nome)
        return {"ok": True, "msg": "Tema adicionado"}

    def a_temas_fora_do_foco(self, d):
        from cortes import config
        from cortes.temas import no_foco
        cfg = config.carregar(self.base)
        fora = [t["id"] for t in self._q("SELECT id, nome FROM temas WHERE ativo=1") if not no_foco(cfg, t["nome"])]
        for i in fora:
            self._x("UPDATE temas SET ativo=0, motivo_inativo='fora do foco (painel)' WHERE id=?", i)
        return {"ok": True, "msg": f"{len(fora)} tema(s) fora do foco desligado(s)"}

    # ---------------------------------------------------------------- chaves de IA
    def _variavel_da_chave(self, d):
        """(provedor do catálogo, nome do provedor no rodízio, variável do .env) ou levanta ValueError."""
        cat = carregar_catalogo().get(str(d.get("provedor") or ""))
        if not cat:
            raise ValueError("provedor desconhecido")
        try:
            i = int(d.get("indice") or 1)
        except (TypeError, ValueError):
            raise ValueError("número da chave inválido") from None
        if not 1 <= i <= 9:
            raise ValueError("número da chave inválido")
        return cat, (cat.nome if i == 1 else f"{cat.nome}#{i}"), (cat.env if i == 1 else f"{cat.env}_{i}")

    def a_backup(self, d):
        """Copia os bancos para backups/backup_AAAA-MM-DD_HHMM (cópia consistente, mesmo com o agente rodando).
        Guarda só os 14 mais novos. O .env fica de fora: ele tem as chaves."""
        pasta = self.base / "backups" / time.strftime("backup_%Y-%m-%d_%H%M%S")
        pasta.mkdir(parents=True)
        n = 0
        for nome in ("agente.db", "cortes.db"):
            origem = self.base / "dados" / nome
            if not origem.exists():
                continue
            src, dst = sqlite3.connect(origem), sqlite3.connect(pasta / nome)
            try:
                src.backup(dst)
                n += 1
            finally:
                src.close()
                dst.close()
        cfg = self.base / "config.yaml"
        if cfg.exists():
            shutil.copy2(cfg, pasta / "config.yaml")
        for velha in sorted((self.base / "backups").glob("backup_*"), reverse=True)[14:]:
            shutil.rmtree(velha, ignore_errors=True)
        return {"ok": True, "msg": f"Backup feito ({n} banco(s) + config.yaml)"}

    def a_chave_salvar(self, d):
        try:
            cat, prov, var = self._variavel_da_chave(d)
            config.gravar_env(self.base, var, d.get("valor"))
        except ValueError as e:
            return {"ok": False, "erro": str(e)}
        self._x("UPDATE ia_cota SET pausa_ate=0, motivo=NULL WHERE prov=?", prov)   # chave nova: tira a pausa
        return {"ok": True, "msg": f"Chave de {prov} salva. O agente passa a usar em até 10 minutos."}

    def a_chave_testar(self, d):
        try:
            cat, prov, var = self._variavel_da_chave(d)
        except ValueError as e:
            return {"ok": False, "erro": str(e)}
        chave = config.chaves_do_ambiente(self.base).get(var, "").strip()
        if not chave:
            return {"ok": False, "erro": f"{prov} ainda não tem chave cadastrada"}
        r = self.testador(cat, chave)
        estado = self._get("saude_chaves", {}) or {}
        estado[prov] = {"estado": r["estado"], "detalhe": r["detalhe"], "quando": time.time()}
        self._set("saude_chaves", estado)
        return {"ok": True, "msg": {"valida": "Chave válida", "recusada": "O provedor recusou essa chave",
                                    "limite": "Chave ok, mas no limite agora", "sem_rede": "Sem resposta do provedor agora",
                                    "desconhecida": "Não deu para confirmar (o provedor não lista modelos)"}[r["estado"]],
                "estado": r["estado"]}

    # ---------------------------------------------------------------- configurações
    def a_config(self, d):
        mud = d.get("mudancas") or {}
        if not mud:
            return {"ok": False, "erro": "Nada para salvar"}
        arq = self.base / "config.yaml"
        texto = arq.read_text(encoding="utf-8")
        novo = config_editor.aplicar(texto, mud)  # valida tudo antes de gravar
        (self.base / "tmp").mkdir(exist_ok=True)
        (self.base / "tmp" / "config.anterior.yaml").write_text(texto, encoding="utf-8")
        arq.write_text(novo, encoding="utf-8")
        reinicio = [config_editor.POR_CHAVE[k]["rotulo"] for k in mud if config_editor.POR_CHAVE[k]["reinicio"]]
        msg = "Salvo. Vale a partir do próximo ciclo."
        if reinicio:
            msg += " Reinicie o agente para: " + ", ".join(reinicio) + "."
        return {"ok": True, "msg": msg, "reinicio": bool(reinicio)}
