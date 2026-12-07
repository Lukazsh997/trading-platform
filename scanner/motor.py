"""Motor de varredura: percorre o universo de pares e aplica todos os modelos."""

import threading
import time
import traceback
from datetime import datetime

from . import compressao as mod_compressao
from . import confluencia as mod_confluencia
from . import ict as mod_ict
from . import perfil as mod_perfil
from . import vsa as mod_vsa
from . import wyckoff as mod_wyckoff
from .candles import PROVEDOR, Cache, buscar_com_cache, detectar_provedor, listar_universo
from .config import caminho_absoluto

ORDEM_VEREDITO = {"comprar": 0, "preparar": 1, "evitar": 2, "neutro": 3}


class Motor:
    def __init__(self, cfg, notificador=None):
        self.cfg = cfg
        self.notificador = notificador
        self.cache = Cache(caminho_absoluto(cfg, "dados/candles.db"))
        self.trava = threading.Lock()
        self.estado = {
            "ciclo": 0,
            "varrendo": False,
            "atualizado_em": None,
            "duracao_segundos": None,
            "universo": [],
            "resultados": [],
            "alertas_enviados": 0,
            "erros": [],
            "fonte": None,
            "conexao_ok": None,
            "parcial": False,
            "progresso": {"feitos": 0, "total": 0},
        }
        self._universo = []
        self._universo_atualizado = 0

    # ------------------------------------------------------------------ analise
    def analisar_par(self, symbol, timeframe, candles=None, candles_maior=None):
        limite = self.cfg["mercado"]["candles_por_timeframe"]
        pausa = self.cfg["varredura"]["pausa_entre_requisicoes"]
        if candles is None:
            candles = buscar_com_cache(self.cache, symbol, timeframe, limite, pausa)
        if len(candles) < 80:
            return None

        leituras = {}
        if self.cfg["wyckoff"]["ativo"]:
            leituras["wyckoff"] = mod_wyckoff.analisar(candles, self.cfg)
        if self.cfg["ict"]["ativo"]:
            leituras["ict"] = mod_ict.analisar(candles, self.cfg)
        if self.cfg["vsa"]["ativo"]:
            leituras["vsa"] = mod_vsa.analisar(candles, self.cfg)
        if self.cfg["perfil_volume"]["ativo"]:
            leituras["perfil_volume"] = mod_perfil.analisar(candles, self.cfg)
        if self.cfg["compressao"]["ativo"]:
            leituras["compressao"] = mod_compressao.analisar(candles, self.cfg)
        if self.cfg["contexto"]["ativo"]:
            if candles_maior is None:
                try:
                    candles_maior = buscar_com_cache(
                        self.cache, symbol, self.cfg["contexto"]["timeframe"], 260, pausa
                    )
                except Exception:
                    candles_maior = []
            leituras["contexto"] = mod_confluencia.analisar_contexto(candles_maior, self.cfg)

        conf = mod_confluencia.avaliar(candles, leituras, self.cfg)
        ultimo = candles[-1]
        resultado = {
            "symbol": symbol,
            "timeframe": timeframe,
            "preco": ultimo["close"],
            "candle_tempo": ultimo["open_time"],
            "confluencia": conf,
            "candles": [
                {
                    "t": c["open_time"],
                    "o": c["open"],
                    "h": c["high"],
                    "l": c["low"],
                    "c": c["close"],
                    "v": c["volume"],
                }
                for c in candles[-90:]
            ],
        }
        resultado.update(leituras)
        return resultado

    # ---------------------------------------------------------------- varredura
    def universo(self, forcar=False):
        validade = 3600
        if forcar or not self._universo or time.time() - self._universo_atualizado > validade:
            self._universo = listar_universo(self.cfg)
            self._universo_atualizado = time.time()
        return self._universo

    def _publicar_parcial(self, resultados, pares, feitos, erros, inicio):
        with self.trava:
            self.estado.update({
                "varrendo": True,
                "universo": pares,
                "progresso": {"feitos": feitos, "total": len(pares)},
                "resultados": sorted(
                    resultados,
                    key=lambda r: (ORDEM_VEREDITO.get(r["confluencia"]["veredito"], 9),
                                   -r["confluencia"]["score"]),
                ),
                "erros": erros[:20],
                "parcial": True,
                "duracao_segundos": round(time.time() - inicio, 1),
            })

    def varrer_uma_vez(self):
        inicio = time.time()
        with self.trava:
            self.estado["varrendo"] = True
            self.estado["erros"] = []

        # confere a fonte de dados antes de varrer, para dar um erro claro no painel
        try:
            fonte = detectar_provedor()
            with self.trava:
                self.estado["fonte"] = PROVEDOR.get("detalhe") or fonte
                self.estado["conexao_ok"] = True
        except Exception as erro:
            with self.trava:
                self.estado.update({
                    "varrendo": False,
                    "conexao_ok": False,
                    "fonte": None,
                    "atualizado_em": int(time.time()),
                    "erros": [str(erro)],
                })
            print(f"[motor] sem acesso aos dados de mercado: {erro}", flush=True)
            return self.ler_estado()

        resultados, erros = [], []
        enviados = 0
        try:
            pares = self.universo()
        except Exception as erro:
            pares = []
            erros.append(f"universo: {erro}")

        timeframes = self.cfg["mercado"]["timeframes"]
        for indice, symbol in enumerate(pares, start=1):
            candles_maior = None
            if self.cfg["contexto"]["ativo"]:
                try:
                    candles_maior = buscar_com_cache(
                        self.cache,
                        symbol,
                        self.cfg["contexto"]["timeframe"],
                        260,
                        self.cfg["varredura"]["pausa_entre_requisicoes"],
                    )
                except Exception as erro:
                    erros.append(f"{symbol} {self.cfg['contexto']['timeframe']}: {erro}")
            for timeframe in timeframes:
                try:
                    res = self.analisar_par(symbol, timeframe, candles_maior=candles_maior)
                    if not res:
                        continue
                    resultados.append(res)
                    if self.notificador and self.notificador.deve_alertar(res):
                        self.notificador.enviar(res)
                        enviados += 1
                except Exception as erro:
                    erros.append(f"{symbol} {timeframe}: {type(erro).__name__} {erro}")
                    if len(erros) <= 3:
                        traceback.print_exc()
            # publica o que ja foi analisado para o painel nao ficar vazio na 1a varredura
            self._publicar_parcial(resultados, pares, indice, erros, inicio)

        resultados.sort(
            key=lambda r: (
                ORDEM_VEREDITO.get(r["confluencia"]["veredito"], 9),
                -r["confluencia"]["score"],
            )
        )
        with self.trava:
            self.estado.update(
                {
                    "ciclo": self.estado["ciclo"] + 1,
                    "varrendo": False,
                    "atualizado_em": int(time.time()),
                    "duracao_segundos": round(time.time() - inicio, 1),
                    "universo": pares,
                    "resultados": resultados,
                    "alertas_enviados": self.estado.get("alertas_enviados", 0) + enviados,
                    "erros": erros[:20],
                    "parcial": False,
                    "progresso": {"feitos": len(pares), "total": len(pares)},
                }
            )
        return self.ler_estado()

    def ler_estado(self, com_candles=True):
        with self.trava:
            estado = dict(self.estado)
            resultados = estado.get("resultados", [])
            if not com_candles:
                resultados = [
                    {k: v for k, v in r.items() if k != "candles"} for r in resultados
                ]
            estado["resultados"] = resultados
            return estado

    def loop(self, parar: threading.Event):
        intervalo = self.cfg["varredura"]["intervalo_segundos"]
        while not parar.is_set():
            inicio = time.time()
            try:
                estado = self.varrer_uma_vez()
                resumo = resumir(estado)
                print(
                    f"[{datetime.now().strftime('%H:%M:%S')}] ciclo {estado['ciclo']}: "
                    f"{resumo} ({estado['duracao_segundos']}s)",
                    flush=True,
                )
            except Exception as erro:
                print(f"[motor] erro no ciclo: {type(erro).__name__} {erro}", flush=True)
                traceback.print_exc()
            espera = max(5, intervalo - (time.time() - inicio))
            parar.wait(espera)


def resumir(estado):
    contagem = {}
    for r in estado.get("resultados", []):
        chave = r["confluencia"]["veredito"]
        contagem[chave] = contagem.get(chave, 0) + 1
    partes = [f"{k}={v}" for k, v in sorted(contagem.items(), key=lambda kv: ORDEM_VEREDITO.get(kv[0], 9))]
    return (
        f"{len(estado.get('universo', []))} pares, {len(estado.get('resultados', []))} leituras"
        + (" | " + ", ".join(partes) if partes else "")
        + (f" | {len(estado.get('erros', []))} erros" if estado.get("erros") else "")
    )
