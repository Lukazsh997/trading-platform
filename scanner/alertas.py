"""Envio de alertas: console, arquivo, Telegram, webhook, WhatsApp (CallMeBot) e ligacao (Twilio)."""

import base64
import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .config import caminho_absoluto


def _agora_local():
    return datetime.now().strftime("%d/%m %H:%M")


def _post(url, dados, cabecalhos=None, json_body=False, tempo_limite=12):
    cabecalhos = dict(cabecalhos or {})
    if json_body:
        corpo = json.dumps(dados).encode("utf-8")
        cabecalhos.setdefault("Content-Type", "application/json")
    else:
        corpo = urllib.parse.urlencode(dados).encode("utf-8")
        cabecalhos.setdefault("Content-Type", "application/x-www-form-urlencoded")
    pedido = urllib.request.Request(url, data=corpo, headers=cabecalhos, method="POST")
    with urllib.request.urlopen(pedido, timeout=tempo_limite) as resposta:
        return resposta.read().decode("utf-8", "replace")[:300]


def _get(url, tempo_limite=12):
    pedido = urllib.request.Request(url, headers={"User-Agent": "scanner-wyckoff/1.0"})
    with urllib.request.urlopen(pedido, timeout=tempo_limite) as resposta:
        return resposta.read().decode("utf-8", "replace")[:300]


def montar_mensagem(res, curta=False):
    veredito = res["confluencia"]["veredito_texto"]
    simbolo = res["symbol"]
    tf = res["timeframe"]
    score = res["confluencia"]["score"]
    if curta:
        return f"{simbolo} {tf}: {veredito}, score {score:.0f}"

    linhas = [f"{simbolo} - {tf} - {veredito} (score {score:.0f}/100)", ""]
    wyck = res.get("wyckoff") or {}
    if wyck.get("fase_nome"):
        linhas.append(f"Wyckoff: {wyck['fase_nome']}")
    eventos = [e for e in wyck.get("eventos", [])]
    if eventos:
        from .wyckoff import NOMES_EVENTOS

        for ev in eventos:
            linhas.append(f"  - {NOMES_EVENTOS.get(ev['tipo'], ev['tipo'])} ({ev['detalhe']})")
    if res["confluencia"].get("a_favor"):
        linhas.append("")
        linhas.append("A favor:")
        for item in res["confluencia"]["a_favor"][:5]:
            linhas.append(f"  + {item['nome']}: {item['resumo']}")
    if res["confluencia"].get("ressalvas"):
        linhas.append("")
        linhas.append("Ressalvas:")
        for item in res["confluencia"]["ressalvas"][:4]:
            linhas.append(f"  - {item}")
    niveis = res["confluencia"].get("niveis")
    if niveis:
        def _n(valor):
            return format(valor, ".6g") if isinstance(valor, (int, float)) else "-"

        linhas.append("")
        linhas.append(
            f"Entrada {_n(niveis.get('entrada'))} | Stop {_n(niveis.get('stop'))} | "
            f"Alvo 1 {_n(niveis.get('alvo1'))} | Alvo 2 {_n(niveis.get('alvo2'))}"
        )
        linhas.append(
            f"R:R {niveis.get('risco_retorno')} (alvo 1) / "
            f"{niveis.get('risco_retorno_alvo2')} (projecao) | "
            f"risco {niveis.get('risco_percentual')}% do preco"
        )
        if niveis.get("entrada_ideal") is not None:
            linhas.append(
                f"Zona ideal de entrada: {_n(niveis['entrada_ideal'])}"
                + (f" ({niveis['distancia_entrada_atr']}x ATR daqui)"
                   if niveis.get("distancia_entrada_atr") is not None else "")
            )
    if res["confluencia"].get("gatilho"):
        linhas.append(f"Gatilho: {res['confluencia']['gatilho']}")
    linhas.append("")
    linhas.append(f"Preco {res['preco']:.6g} - {_agora_local()}")
    return "\n".join(linhas)


class Notificador:
    def __init__(self, cfg):
        self.cfg = cfg
        self.canais = cfg["alertas"]["canais"]
        banco = caminho_absoluto(cfg, "dados/alertas.db")
        os.makedirs(os.path.dirname(banco), exist_ok=True)
        self.con = sqlite3.connect(banco, check_same_thread=False)
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS enviados (
                   chave TEXT PRIMARY KEY, criado_em INTEGER)"""
        )
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS historico (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   criado_em INTEGER, symbol TEXT, timeframe TEXT,
                   veredito TEXT, score REAL, mensagem TEXT, payload TEXT)"""
        )
        self.con.commit()
        self.erros = []

    # ----------------------------------------------------------------- controle
    def _chave(self, res):
        eventos = "+".join(sorted(e["tipo"] for e in (res.get("wyckoff") or {}).get("eventos", [])))
        faixa = (res.get("wyckoff") or {}).get("faixa") or {}
        marca = int(faixa.get("fim_tempo", 0) / 3_600_000) if faixa else 0
        return f"{res['symbol']}|{res['timeframe']}|{res['confluencia']['veredito']}|{eventos}|{marca}"

    def deve_alertar(self, res):
        conf = res["confluencia"]
        if conf["veredito"] not in ("comprar", "preparar", "evitar"):
            return False
        if conf["score"] < self.cfg["alertas"]["score_minimo"]:
            return False
        eventos = {e["tipo"] for e in (res.get("wyckoff") or {}).get("eventos", [])}
        exigidos = set(self.cfg["alertas"].get("eventos_que_ligam") or [])
        if exigidos and conf["veredito"] != "comprar" and not (eventos & exigidos):
            return False
        chave = self._chave(res)
        cooldown = self.cfg["alertas"]["cooldown_minutos"] * 60
        cur = self.con.execute("SELECT criado_em FROM enviados WHERE chave=?", (chave,))
        linha = cur.fetchone()
        agora = int(time.time())
        if linha and agora - linha[0] < cooldown:
            return False
        self.con.execute(
            "INSERT OR REPLACE INTO enviados (chave, criado_em) VALUES (?,?)", (chave, agora)
        )
        self.con.commit()
        return True

    def historico(self, limite=50):
        cur = self.con.execute(
            """SELECT criado_em, symbol, timeframe, veredito, score, mensagem
               FROM historico ORDER BY id DESC LIMIT ?""",
            (limite,),
        )
        return [
            {
                "criado_em": l[0],
                "symbol": l[1],
                "timeframe": l[2],
                "veredito": l[3],
                "score": l[4],
                "mensagem": l[5],
            }
            for l in cur.fetchall()
        ]

    # ----------------------------------------------------------------- envio
    def enviar(self, res):
        mensagem = montar_mensagem(res)
        conf = res["confluencia"]
        self.con.execute(
            """INSERT INTO historico (criado_em, symbol, timeframe, veredito, score, mensagem, payload)
               VALUES (?,?,?,?,?,?,?)""",
            (
                int(time.time()),
                res["symbol"],
                res["timeframe"],
                conf["veredito"],
                conf["score"],
                mensagem,
                json.dumps(
                    {"niveis": conf.get("niveis"), "a_favor": conf.get("a_favor")}, default=str
                ),
            ),
        )
        self.con.commit()

        if self.canais.get("console", {}).get("ativo"):
            print("\n" + "=" * 62 + f"\n{mensagem}\n" + "=" * 62, flush=True)

        arquivo = self.canais.get("arquivo", {})
        if arquivo.get("ativo"):
            caminho = caminho_absoluto(self.cfg, arquivo.get("caminho", "dados/alertas.log"))
            os.makedirs(os.path.dirname(caminho), exist_ok=True)
            with open(caminho, "a", encoding="utf-8") as arq:
                arq.write(f"[{datetime.now(timezone.utc).isoformat()}] {mensagem}\n\n")

        telegram = self.canais.get("telegram", {})
        if telegram.get("ativo") and telegram.get("token") and telegram.get("chat_id"):
            self._tentar(
                "telegram",
                lambda: _post(
                    f"https://api.telegram.org/bot{telegram['token']}/sendMessage",
                    {"chat_id": telegram["chat_id"], "text": mensagem,
                     "disable_web_page_preview": "true"},
                ),
            )

        webhook = self.canais.get("webhook", {})
        if webhook.get("ativo") and webhook.get("url"):
            self._tentar(
                "webhook",
                lambda: _post(
                    webhook["url"],
                    {
                        "symbol": res["symbol"],
                        "timeframe": res["timeframe"],
                        "veredito": conf["veredito"],
                        "score": conf["score"],
                        "preco": res["preco"],
                        "niveis": conf.get("niveis"),
                        "mensagem": mensagem,
                    },
                    cabecalhos=webhook.get("cabecalhos"),
                    json_body=True,
                ),
            )

        whats = self.canais.get("callmebot_whatsapp", {})
        if whats.get("ativo") and whats.get("telefone") and whats.get("apikey"):
            url = "https://api.callmebot.com/whatsapp.php?" + urllib.parse.urlencode(
                {"phone": whats["telefone"], "text": mensagem, "apikey": whats["apikey"]}
            )
            self._tentar("callmebot", lambda: _get(url))

        ligacao = self.canais.get("ligacao_twilio", {})
        if ligacao.get("ativo") and ligacao.get("account_sid") and ligacao.get("auth_token"):
            if not ligacao.get("somente_score_forte") or conf["score"] >= self.cfg["alertas"]["score_forte"]:
                self._tentar("ligacao_twilio", lambda: self._ligar(res))

        return mensagem

    def _ligar(self, res):
        cfg = self.canais["ligacao_twilio"]
        conf = res["confluencia"]
        falado = (
            f"Alerta do scanner. {res['symbol']} no tempo grafico de {res['timeframe']}. "
            f"{conf['veredito_texto']}. Score {int(conf['score'])} de 100."
        )
        twiml = f"<Response><Say language='pt-BR'>{falado}</Say><Pause length='1'/><Say language='pt-BR'>{falado}</Say></Response>"
        url = f"https://api.twilio.com/2010-04-01/Accounts/{cfg['account_sid']}/Calls.json"
        credencial = base64.b64encode(
            f"{cfg['account_sid']}:{cfg['auth_token']}".encode()
        ).decode()
        return _post(
            url,
            {"From": cfg["de"], "To": cfg["para"], "Twiml": twiml},
            cabecalhos={"Authorization": f"Basic {credencial}"},
        )

    def _tentar(self, nome, funcao):
        try:
            funcao()
        except Exception as erro:
            texto = f"{nome}: {type(erro).__name__} {erro}"
            self.erros.append(texto)
            self.erros = self.erros[-20:]
            print(f"[alerta] falha ao enviar por {texto}", flush=True)

    def testar_canais(self):
        """Dispara uma mensagem de teste por todos os canais ativos."""
        exemplo = {
            "symbol": "TESTE",
            "timeframe": "5m",
            "preco": 1.2345,
            "wyckoff": {"fase_nome": "Fase C - teste final (spring / upthrust)", "eventos": []},
            "confluencia": {
                "veredito": "comprar",
                "veredito_texto": "VALE A PENA COMPRAR (mensagem de teste)",
                "score": 72.0,
                "a_favor": [{"nome": "Wyckoff", "resumo": "mensagem de teste"}],
                "ressalvas": [],
                "niveis": {"entrada": 1.2345, "stop": 1.2, "alvo1": 1.3, "risco_retorno": 1.9},
                "gatilho": "mensagem de teste",
            },
        }
        self.enviar(exemplo)
        return self.erros
