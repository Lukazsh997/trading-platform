"""Acesso aos dados publicos de mercado (sem chave de API) com cache em SQLite.

Fonte principal: Binance. Se nenhum host da Binance responder (bloqueio de rede, DNS,
restricao regional), o scanner troca sozinho para a API publica da Bybit, que usa o mesmo
formato de simbolo (BTCUSDT) e tambem nao exige conta.
"""

import json
import os
import sqlite3
import time
import urllib.error
import urllib.parse
import urllib.request

HOSTS = [
    "https://data-api.binance.vision",
    "https://api.binance.com",
    "https://api1.binance.com",
    "https://api2.binance.com",
]

MS_POR_TIMEFRAME = {
    "1m": 60_000,
    "3m": 180_000,
    "5m": 300_000,
    "15m": 900_000,
    "30m": 1_800_000,
    "1h": 3_600_000,
    "2h": 7_200_000,
    "4h": 14_400_000,
    "1d": 86_400_000,
}

SUFIXOS_ALAVANCADOS = ("UPUSDT", "DOWNUSDT", "BULLUSDT", "BEARUSDT")

HOST_BYBIT = "https://api.bybit.com"
INTERVALOS_BYBIT = {
    "1m": "1", "3m": "3", "5m": "5", "15m": "15", "30m": "30",
    "1h": "60", "2h": "120", "4h": "240", "1d": "D",
}

# provedor em uso; detectado na primeira chamada e reaproveitado
PROVEDOR = {"nome": None, "detalhe": "", "detectado_em": 0}


class ErroRede(Exception):
    pass


def _requisitar(caminho, parametros=None, tentativas=3, tempo_limite=15):
    consulta = ("?" + urllib.parse.urlencode(parametros)) if parametros else ""
    ultimo_erro = None
    for tentativa in range(tentativas):
        for host in HOSTS:
            url = host + caminho + consulta
            try:
                pedido = urllib.request.Request(
                    url, headers={"User-Agent": "scanner-wyckoff/1.0"}
                )
                with urllib.request.urlopen(pedido, timeout=tempo_limite) as resposta:
                    return json.loads(resposta.read().decode("utf-8"))
            except urllib.error.HTTPError as erro:
                corpo = ""
                try:
                    corpo = erro.read().decode("utf-8")[:200]
                except Exception:
                    pass
                ultimo_erro = f"HTTP {erro.code} em {host}: {corpo}"
                if erro.code in (418, 429):
                    time.sleep(2 + tentativa * 3)
            except Exception as erro:  # rede, DNS, TLS, timeout
                ultimo_erro = f"{type(erro).__name__} em {host}: {erro}"
        time.sleep(1 + tentativa)
    raise ErroRede(ultimo_erro or "falha desconhecida ao acessar a Binance")


def _requisitar_bybit(caminho, parametros=None, tentativas=2, tempo_limite=15):
    consulta = ("?" + urllib.parse.urlencode(parametros)) if parametros else ""
    ultimo_erro = None
    for tentativa in range(tentativas):
        url = HOST_BYBIT + caminho + consulta
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "scanner-wyckoff/1.0"})
            with urllib.request.urlopen(pedido, timeout=tempo_limite) as resposta:
                dados = json.loads(resposta.read().decode("utf-8"))
            if dados.get("retCode") not in (0, None):
                raise ErroRede(f"bybit retCode={dados.get('retCode')} {dados.get('retMsg')}")
            return dados.get("result") or {}
        except Exception as erro:
            ultimo_erro = f"{type(erro).__name__} em bybit: {erro}"
            time.sleep(1 + tentativa)
    raise ErroRede(ultimo_erro or "falha ao acessar a Bybit")


def detectar_provedor(forcar=False):
    """Escolhe a fonte de dados disponivel: Binance e, se falhar, Bybit."""
    if PROVEDOR["nome"] and not forcar and time.time() - PROVEDOR["detectado_em"] < 1800:
        return PROVEDOR["nome"]
    erros = []
    try:
        _requisitar("/api/v3/ping", tentativas=1, tempo_limite=8)
        PROVEDOR.update({"nome": "binance", "detalhe": "Binance (dados publicos)",
                         "detectado_em": time.time()})
        return "binance"
    except Exception as erro:
        erros.append(str(erro))
    try:
        _requisitar_bybit("/v5/market/time", tentativas=1, tempo_limite=8)
        PROVEDOR.update({"nome": "bybit",
                         "detalhe": "Bybit (Binance inacessivel desta rede)",
                         "detectado_em": time.time()})
        return "bybit"
    except Exception as erro:
        erros.append(str(erro))
    PROVEDOR.update({"nome": None, "detalhe": " | ".join(erros), "detectado_em": time.time()})
    raise ErroRede(
        "nenhuma fonte de dados respondeu. Verifique a internet, o firewall/antivirus, "
        "VPN ou proxy. Detalhe: " + " | ".join(erros)[:400]
    )


def diagnosticar():
    """Testa cada endereco individualmente; util quando o painel nao traz dados."""
    linhas = []
    for host in HOSTS:
        url = host + "/api/v3/ping"
        inicio = time.time()
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "scanner-wyckoff/1.0"})
            with urllib.request.urlopen(pedido, timeout=8) as resposta:
                resposta.read()
            linhas.append((host, True, f"ok em {int((time.time()-inicio)*1000)} ms"))
        except Exception as erro:
            linhas.append((host, False, f"{type(erro).__name__}: {erro}"))
    try:
        _requisitar_bybit("/v5/market/time", tentativas=1, tempo_limite=8)
        linhas.append((HOST_BYBIT, True, "ok"))
    except Exception as erro:
        linhas.append((HOST_BYBIT, False, f"{type(erro).__name__}: {erro}"))
    proxies = {
        chave: valor
        for chave, valor in os.environ.items()
        if chave.lower() in ("http_proxy", "https_proxy", "all_proxy", "no_proxy")
    }
    return linhas, proxies


def testar_conexao():
    try:
        nome = detectar_provedor(forcar=True)
        if nome == "binance":
            servidor = _requisitar("/api/v3/time", tentativas=1)
            return True, f"Binance ok (hora do servidor: {servidor.get('serverTime')})"
        servidor = _requisitar_bybit("/v5/market/time", tentativas=1)
        return True, (
            "Bybit ok - a Binance nao respondeu desta rede, o scanner vai usar a Bybit "
            f"(hora do servidor: {servidor.get('timeSecond')})"
        )
    except Exception as erro:
        return False, str(erro)


# --------------------------------------------------------------------------- cache


class Cache:
    def __init__(self, caminho):
        os.makedirs(os.path.dirname(os.path.abspath(caminho)), exist_ok=True)
        self.caminho = caminho
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS candles (
                   symbol TEXT, interval TEXT, open_time INTEGER,
                   open REAL, high REAL, low REAL, close REAL, volume REAL, trades INTEGER,
                   PRIMARY KEY (symbol, interval, open_time))"""
        )
        self.con.commit()

    def gravar(self, symbol, interval, candles):
        if not candles:
            return
        self.con.executemany(
            """INSERT OR REPLACE INTO candles
               (symbol, interval, open_time, open, high, low, close, volume, trades)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            [
                (
                    symbol,
                    interval,
                    c["open_time"],
                    c["open"],
                    c["high"],
                    c["low"],
                    c["close"],
                    c["volume"],
                    c.get("trades", 0),
                )
                for c in candles
            ],
        )
        self.con.commit()

    def ler(self, symbol, interval, limite):
        cur = self.con.execute(
            """SELECT open_time, open, high, low, close, volume, trades FROM candles
               WHERE symbol=? AND interval=? ORDER BY open_time DESC LIMIT ?""",
            (symbol, interval, limite),
        )
        linhas = cur.fetchall()[::-1]
        return [
            {
                "open_time": l[0],
                "open": l[1],
                "high": l[2],
                "low": l[3],
                "close": l[4],
                "volume": l[5],
                "trades": l[6],
            }
            for l in linhas
        ]

    def limpar_antigos(self, dias=30):
        corte = int((time.time() - dias * 86400) * 1000)
        self.con.execute("DELETE FROM candles WHERE open_time < ?", (corte,))
        self.con.commit()


# --------------------------------------------------------------------------- dados


def _converter(linhas):
    saida = []
    for l in linhas:
        saida.append(
            {
                "open_time": int(l[0]),
                "open": float(l[1]),
                "high": float(l[2]),
                "low": float(l[3]),
                "close": float(l[4]),
                "volume": float(l[5]),
                "close_time": int(l[6]),
                "trades": int(l[8]) if len(l) > 8 else 0,
            }
        )
    return saida


def _klines_bybit(symbol, interval, limite):
    intervalo = INTERVALOS_BYBIT.get(interval)
    if not intervalo:
        raise ErroRede(f"timeframe {interval} nao suportado na Bybit")
    resultado = _requisitar_bybit(
        "/v5/market/kline",
        {"category": "spot", "symbol": symbol, "interval": intervalo,
         "limit": min(int(limite) + 1, 1000)},
    )
    passo = MS_POR_TIMEFRAME.get(interval, 300_000)
    saida = []
    for l in reversed(resultado.get("list") or []):  # a Bybit devolve do mais novo ao mais antigo
        inicio = int(l[0])
        saida.append({
            "open_time": inicio,
            "open": float(l[1]),
            "high": float(l[2]),
            "low": float(l[3]),
            "close": float(l[4]),
            "volume": float(l[5]),
            "close_time": inicio + passo - 1,
            "trades": 0,
        })
    return saida


def buscar_klines(symbol, interval, limite=400, fim=None):
    """Candles fechados mais recentes. O candle em formacao e descartado."""
    if detectar_provedor() == "bybit":
        candles = _klines_bybit(symbol, interval, limite)
    else:
        parametros = {"symbol": symbol, "interval": interval, "limit": min(int(limite) + 1, 1000)}
        if fim:
            parametros["endTime"] = int(fim)
        candles = _converter(_requisitar("/api/v3/klines", parametros))
    agora = int(time.time() * 1000)
    candles = [c for c in candles if c["close_time"] < agora]
    return candles[-limite:]


def buscar_com_cache(cache, symbol, interval, limite=400, pausa=0.0):
    """Usa o cache e completa apenas o que falta na ponta."""
    armazenados = cache.ler(symbol, interval, limite) if cache else []
    passo = MS_POR_TIMEFRAME.get(interval, 300_000)
    agora = int(time.time() * 1000)
    precisa = limite
    if armazenados:
        ultimo = armazenados[-1]["open_time"]
        faltando = max(0, int((agora - ultimo) / passo))
        precisa = min(limite, max(2, faltando + 2))
        if faltando == 0:
            return armazenados
    novos = buscar_klines(symbol, interval, limite=precisa)
    if pausa:
        time.sleep(pausa)
    if cache:
        cache.gravar(symbol, interval, novos)
        return cache.ler(symbol, interval, limite)
    mapa = {c["open_time"]: c for c in armazenados}
    for c in novos:
        mapa[c["open_time"]] = c
    return [mapa[k] for k in sorted(mapa)][-limite:]


def listar_universo(cfg):
    """Pares negociaveis conforme a configuracao (lista fixa ou top volume 24h)."""
    uni = cfg["universo"]
    if uni.get("modo") == "lista_fixa" or uni.get("lista_fixa"):
        return list(dict.fromkeys(uni.get("lista_fixa") or uni.get("incluir_sempre", [])))

    cotacao = cfg["mercado"]["moeda_cotacao"]
    excluir = set(uni.get("excluir") or [])

    if detectar_provedor() == "bybit":
        info = _requisitar_bybit("/v5/market/instruments-info", {"category": "spot"})
        negociaveis = {
            s["symbol"]
            for s in info.get("list", [])
            if s.get("status") == "Trading" and s.get("quoteCoin") == cotacao
        }
        resultado = _requisitar_bybit("/v5/market/tickers", {"category": "spot"})
        tickers = [
            {"symbol": t.get("symbol"), "quoteVolume": t.get("turnover24h")}
            for t in resultado.get("list", [])
        ]
    else:
        info = _requisitar("/api/v3/exchangeInfo", {"permissions": "SPOT"})
        negociaveis = {
            s["symbol"]
            for s in info.get("symbols", [])
            if s.get("status") == "TRADING" and s.get("quoteAsset") == cotacao
        }
        tickers = _requisitar("/api/v3/ticker/24hr")

    candidatos = []
    for t in tickers:
        sym = t.get("symbol", "")
        if sym not in negociaveis or sym in excluir:
            continue
        if uni.get("excluir_alavancados") and sym.endswith(SUFIXOS_ALAVANCADOS):
            continue
        volume_usd = float(t.get("quoteVolume") or 0.0)
        if volume_usd < float(uni.get("volume_minimo_usd_24h") or 0):
            continue
        candidatos.append((sym, volume_usd))

    candidatos.sort(key=lambda x: x[1], reverse=True)
    lista = [s for s, _ in candidatos[: int(uni.get("quantidade") or 50)]]
    for sym in uni.get("incluir_sempre") or []:
        if sym in negociaveis and sym not in lista and sym not in excluir:
            lista.append(sym)
    return lista
