"""Acesso aos dados publicos da Binance (sem chave de API) com cache em SQLite."""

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


def testar_conexao():
    try:
        _requisitar("/api/v3/ping", tentativas=1)
        servidor = _requisitar("/api/v3/time", tentativas=1)
        return True, f"conexao ok (hora do servidor: {servidor.get('serverTime')})"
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


def buscar_klines(symbol, interval, limite=400, fim=None):
    """Candles fechados mais recentes. O candle em formacao e descartado."""
    parametros = {"symbol": symbol, "interval": interval, "limit": min(int(limite) + 1, 1000)}
    if fim:
        parametros["endTime"] = int(fim)
    dados = _requisitar("/api/v3/klines", parametros)
    candles = _converter(dados)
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
