"""Geradores de candles sinteticos para validar os detectores sem depender de rede."""

import math
import random

PASSO_5M = 300_000
INICIO = 1_700_000_000_000


def _candle(t, abertura, maxima, minima, fechamento, volume):
    return {
        "open_time": t,
        "open": round(abertura, 6),
        "high": round(max(maxima, abertura, fechamento), 6),
        "low": round(min(minima, abertura, fechamento), 6),
        "close": round(fechamento, 6),
        "volume": round(volume, 4),
        "close_time": t + PASSO_5M - 1,
        "trades": 100,
    }


def tendencia(n, preco_inicial=100.0, variacao_total=-0.18, volatilidade=0.0035,
              volume=1000.0, t0=INICIO, semente=7):
    """Tendencia limpa (sem grandes retracoes), usada como contexto antes da faixa."""
    rnd = random.Random(semente)
    candles = []
    preco = preco_inicial
    passo = (preco_inicial * variacao_total) / n
    for i in range(n):
        abertura = preco
        fechamento = preco + passo + rnd.uniform(-0.2, 0.2) * abs(passo)
        corpo_alto = max(abertura, fechamento)
        corpo_baixo = min(abertura, fechamento)
        maxima = corpo_alto + abs(preco) * volatilidade * rnd.uniform(0.1, 0.5)
        minima = corpo_baixo - abs(preco) * volatilidade * rnd.uniform(0.1, 0.5)
        candles.append(_candle(t0 + i * PASSO_5M, abertura, maxima, minima, fechamento,
                               volume * rnd.uniform(0.8, 1.2)))
        preco = fechamento
    return candles


def faixa(n, topo=102.0, fundo=98.0, volume_inicial=1200.0, volume_final=500.0,
          t0=INICIO, semente=11, ciclos=3.2):
    """Lateralizacao com toques nas duas bordas e volume secando."""
    rnd = random.Random(semente)
    candles = []
    altura = topo - fundo
    meio = (topo + fundo) / 2.0
    for i in range(n):
        fase = 2 * math.pi * ciclos * i / n
        centro = meio + (altura * 0.33) * math.sin(fase)
        abertura = centro + rnd.uniform(-0.05, 0.05) * altura
        fechamento = centro + rnd.uniform(-0.08, 0.08) * altura
        corpo_alto = max(abertura, fechamento)
        corpo_baixo = min(abertura, fechamento)
        # pavios encostam nas bordas quando o ciclo esta no extremo
        alcance_topo = max(0.0, math.sin(fase))
        alcance_fundo = max(0.0, -math.sin(fase))
        maxima = corpo_alto + altura * (0.10 + 0.14 * alcance_topo) * rnd.uniform(0.7, 1.1)
        minima = corpo_baixo - altura * (0.10 + 0.14 * alcance_fundo) * rnd.uniform(0.7, 1.1)
        maxima = min(maxima, topo + altura * 0.01)
        minima = max(minima, fundo - altura * 0.01)
        volume = volume_inicial + (volume_final - volume_inicial) * (i / max(1, n - 1))
        candles.append(_candle(t0 + i * PASSO_5M, abertura, maxima, minima, fechamento,
                               volume * rnd.uniform(0.85, 1.15)))
    return candles


def anexar(candles, abertura, maxima, minima, fechamento, volume):
    t = candles[-1]["open_time"] + PASSO_5M
    candles.append(_candle(t, abertura, maxima, minima, fechamento, volume))
    return candles


def cenario_acumulacao():
    """Queda -> faixa com volume secando -> spring -> teste de volume baixo."""
    base = tendencia(70, preco_inicial=122.0, variacao_total=-0.18, volume=1400.0, semente=3)
    t0 = base[-1]["open_time"] + PASSO_5M
    lateral = faixa(52, topo=102.0, fundo=98.0, volume_inicial=1300.0, volume_final=520.0,
                    t0=t0, semente=5)
    candles = base + lateral
    media = sum(c["volume"] for c in lateral[-20:]) / 20
    # candles neutros, spring, retomada e teste
    anexar(candles, 99.6, 100.1, 99.2, 99.5, media * 0.8)
    anexar(candles, 99.5, 99.8, 97.45, 98.85, media * 2.1)      # spring
    anexar(candles, 98.85, 99.9, 98.7, 99.75, media * 1.3)
    anexar(candles, 99.75, 100.0, 98.15, 99.3, media * 0.45)    # teste com volume baixo
    anexar(candles, 99.3, 100.4, 99.2, 100.2, media * 0.9)
    return candles


def cenario_distribuicao():
    """Alta -> faixa -> upthrust (varrida do topo com rejeicao)."""
    base = tendencia(70, preco_inicial=82.0, variacao_total=0.20, volume=1400.0, semente=4)
    t0 = base[-1]["open_time"] + PASSO_5M
    lateral = faixa(52, topo=102.0, fundo=98.0, volume_inicial=1300.0, volume_final=560.0,
                    t0=t0, semente=9)
    candles = base + lateral
    media = sum(c["volume"] for c in lateral[-20:]) / 20
    anexar(candles, 100.4, 101.0, 100.1, 100.8, media * 0.85)
    anexar(candles, 100.8, 102.6, 100.6, 101.1, media * 2.2)    # upthrust
    anexar(candles, 101.1, 101.3, 100.0, 100.2, media * 1.2)
    anexar(candles, 100.2, 100.5, 99.6, 99.8, media * 1.0)
    return candles


def cenario_tendencia_forte():
    """Tendencia continua: nao deve ser lida como faixa de negociacao."""
    return tendencia(170, preco_inicial=60.0, variacao_total=0.55, volatilidade=0.004,
                     volume=900.0, semente=21)


def cenario_fvg_alta():
    """Lateral curta, deslocamento de alta com gap e reteste do gap."""
    candles = faixa(80, topo=50.4, fundo=49.6, volume_inicial=600.0, volume_final=600.0, semente=13)
    media = 600.0
    anexar(candles, 50.0, 50.2, 49.9, 50.1, media)
    anexar(candles, 50.1, 52.0, 50.05, 51.9, media * 3.0)   # deslocamento
    anexar(candles, 51.9, 52.4, 51.0, 52.1, media * 1.5)    # low 51.0 > high 50.2 -> FVG
    anexar(candles, 52.1, 52.2, 51.2, 51.4, media * 0.8)
    anexar(candles, 51.4, 51.5, 50.6, 50.8, media * 0.7)    # volta para dentro do gap
    return candles


def cenario_vsa():
    """Faixa calma e, no fim, barra sem oferta e volume de parada (absorcao)."""
    candles = faixa(90, topo=20.4, fundo=19.6, volume_inicial=900.0, volume_final=900.0,
                    semente=17)
    media = 900.0
    anexar(candles, 20.0, 20.05, 19.93, 19.95, media * 0.35)   # sem oferta (no supply)
    anexar(candles, 19.95, 20.02, 19.40, 19.92, media * 2.6)   # volume de parada
    return candles


def cenario_squeeze():
    """Volatilidade comprimida: bandas estreitas apos periodo agitado."""
    rnd = random.Random(31)
    candles = []
    preco = 10.0
    t = INICIO
    for i in range(120):  # fase agitada
        variacao = rnd.uniform(-0.05, 0.05)
        abertura = preco
        fechamento = preco * (1 + variacao)
        candles.append(_candle(t, abertura, max(abertura, fechamento) * 1.01,
                               min(abertura, fechamento) * 0.99, fechamento, 1000))
        preco = fechamento
        t += PASSO_5M
    for i in range(40):  # compressao
        variacao = rnd.uniform(-0.0012, 0.0012)
        abertura = preco
        fechamento = preco * (1 + variacao)
        candles.append(_candle(t, abertura, max(abertura, fechamento) * 1.0005,
                               min(abertura, fechamento) * 0.9995, fechamento, 400))
        preco = fechamento
        t += PASSO_5M
    return candles
