"""Servidor HTTP local: painel e API JSON (apenas biblioteca padrao)."""

import json
import os
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

RAIZ_WEB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "web")

TIPOS = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
}


def criar_servidor(cfg, motor, diario, notificador):
    class Manipulador(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "scanner-wyckoff"

        def log_message(self, formato, *args):  # silencia o log de acesso
            pass

        # ------------------------------------------------------------- utilidades
        def _responder_json(self, dados, codigo=200):
            corpo = json.dumps(dados, default=str).encode("utf-8")
            self.send_response(codigo)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(corpo)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(corpo)

        def _responder_arquivo(self, caminho):
            if not os.path.isfile(caminho):
                self._responder_json({"erro": "nao encontrado"}, 404)
                return
            with open(caminho, "rb") as arq:
                corpo = arq.read()
            extensao = os.path.splitext(caminho)[1].lower()
            self.send_response(200)
            self.send_header("Content-Type", TIPOS.get(extensao, "application/octet-stream"))
            self.send_header("Content-Length", str(len(corpo)))
            self.end_headers()
            self.wfile.write(corpo)

        def _ler_corpo(self):
            tamanho = int(self.headers.get("Content-Length") or 0)
            if not tamanho:
                return {}
            bruto = self.rfile.read(tamanho).decode("utf-8")
            tipo = self.headers.get("Content-Type", "")
            if "json" in tipo:
                return json.loads(bruto or "{}")
            return {k: v[0] for k, v in urllib.parse.parse_qs(bruto).items()}

        # ------------------------------------------------------------------- GET
        def do_GET(self):
            partes = urllib.parse.urlparse(self.path)
            rota = partes.path
            consulta = {k: v[0] for k, v in urllib.parse.parse_qs(partes.query).items()}
            try:
                if rota in ("/", "/index.html", "/painel"):
                    return self._responder_arquivo(os.path.join(RAIZ_WEB, "painel.html"))
                if rota.startswith("/web/"):
                    nome = os.path.basename(rota)
                    return self._responder_arquivo(os.path.join(RAIZ_WEB, nome))

                if rota == "/api/estado":
                    com_candles = consulta.get("candles") == "1"
                    estado = motor.ler_estado(com_candles=com_candles)
                    estado["config"] = {
                        "timeframes": cfg["mercado"]["timeframes"],
                        "score_minimo": cfg["alertas"]["score_minimo"],
                        "score_forte": cfg["alertas"]["score_forte"],
                        "intervalo_segundos": cfg["varredura"]["intervalo_segundos"],
                        "modelos": {
                            chave: {
                                "ativo": cfg[chave]["ativo"],
                                "peso": cfg[chave].get("peso"),
                            }
                            for chave in ("wyckoff", "ict", "vsa", "perfil_volume", "compressao", "contexto")
                        },
                        "modelos_diario": cfg["diario"]["modelos"],
                        "risco_padrao_usd": cfg["diario"]["risco_padrao_usd"],
                    }
                    return self._responder_json(estado)

                if rota == "/api/ativo":
                    symbol = (consulta.get("symbol") or "").upper()
                    timeframe = consulta.get("timeframe") or cfg["mercado"]["timeframes"][0]
                    for res in motor.ler_estado().get("resultados", []):
                        if res["symbol"] == symbol and res["timeframe"] == timeframe:
                            return self._responder_json(res)
                    res = motor.analisar_par(symbol, timeframe)
                    if not res:
                        return self._responder_json({"erro": "sem dados suficientes"}, 404)
                    return self._responder_json(res)

                if rota == "/api/alertas":
                    return self._responder_json(
                        {"alertas": notificador.historico(int(consulta.get("limite") or 50)),
                         "erros": notificador.erros}
                    )

                if rota == "/api/operacoes":
                    return self._responder_json(
                        {"operacoes": diario.listar(status=consulta.get("status"))}
                    )

                if rota == "/api/estatisticas":
                    return self._responder_json(diario.estatisticas())

            except Exception as erro:
                return self._responder_json({"erro": f"{type(erro).__name__}: {erro}"}, 500)
            return self._responder_json({"erro": "rota desconhecida"}, 404)

        # ------------------------------------------------------------------ POST
        def do_POST(self):
            partes = urllib.parse.urlparse(self.path)
            rota = partes.path
            try:
                dados = self._ler_corpo()
                if rota == "/api/varrer":
                    threading.Thread(target=motor.varrer_uma_vez, daemon=True).start()
                    return self._responder_json({"ok": True, "mensagem": "varredura iniciada"})

                if rota == "/api/operacoes":
                    id_novo = diario.criar(dados)
                    return self._responder_json({"ok": True, "operacao": diario.obter(id_novo)})

                if rota == "/api/operacoes/fechar":
                    operacao = diario.fechar(
                        int(dados["id"]), dados["saida"], dados.get("fechado_em"), dados.get("notas")
                    )
                    return self._responder_json({"ok": True, "operacao": operacao})

                if rota == "/api/operacoes/atualizar":
                    operacao = diario.atualizar(int(dados.pop("id")), dados)
                    return self._responder_json({"ok": True, "operacao": operacao})

                if rota == "/api/operacoes/remover":
                    diario.remover(int(dados["id"]))
                    return self._responder_json({"ok": True})

                if rota == "/api/testar-alertas":
                    erros = notificador.testar_canais()
                    return self._responder_json({"ok": not erros, "erros": erros})

            except Exception as erro:
                return self._responder_json({"erro": f"{type(erro).__name__}: {erro}"}, 400)
            return self._responder_json({"erro": "rota desconhecida"}, 404)

    servidor = ThreadingHTTPServer((cfg["servidor"]["host"], int(cfg["servidor"]["porta"])), Manipulador)
    servidor.daemon_threads = True
    return servidor
