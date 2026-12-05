"""O que acontece com um corte depois de uma tentativa de post (só banco, nada de TikTok).

fila ─► postado     confirmado pelo TikTok
fila ─► verificar   clicou em Publicar e a confirmação não veio: NÃO reposta sozinho
fila ─► falhou      MAX_TENTATIVAS erros no mesmo corte
Depois de um erro a postagem inteira espera (30 min, 1 h, 2 h... até 6 h), para uma queda de internet
ou login vencido não queimar a fila.
"""
import time

MAX_TENTATIVAS = 3
ESPERA_S = 30 * 60
ESPERA_MAX_S = 6 * 3600


def em_espera(db, agora=None):
    return (agora or time.time()) < (db.get("postagem_espera_ate", 0) or 0)


def zerar_espera(db):
    db.set("postagem_falhas_seguidas", 0)
    db.set("postagem_espera_ate", 0)


def registrar_falha(db, c, erro, agora=None):
    agora = time.time() if agora is None else agora
    seguidas = (db.get("postagem_falhas_seguidas", 0) or 0) + 1
    db.set("postagem_falhas_seguidas", seguidas)
    db.set("postagem_espera_ate", agora + min(ESPERA_S * 2 ** (seguidas - 1), ESPERA_MAX_S))
    db.x("UPDATE cortes SET tentativas=COALESCE(tentativas,0)+1, erro=? WHERE id=?", str(erro)[:500], c["id"])
    db.x("UPDATE cortes SET status='falhou' WHERE id=? AND tentativas>=?", c["id"], MAX_TENTATIVAS)
    return db.q("SELECT status, tentativas FROM cortes WHERE id=?", c["id"])[0]


def registrar_incerto(db, c, agora=None):
    """Marca 'postado' (hora) para contar no limite diário e no intervalo entre posts."""
    db.x("UPDATE cortes SET status='verificar', postado=?, erro=? WHERE id=?",
         time.time() if agora is None else agora,
         "Cliquei em Publicar, mas o TikTok não confirmou. Confira no perfil.", c["id"])
