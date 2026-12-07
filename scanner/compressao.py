"""Compressao de volatilidade: squeeze de Bollinger dentro de Keltner, NR7 e contracao de ATR.

Nao aponta direcao sozinho; mede quanta energia esta acumulada para o rompimento.
"""

from .indicadores import (
    atr,
    atr_serie,
    bollinger,
    fechamentos,
    keltner,
    largura_bollinger_serie,
    percentil,
    spread,
)


def analisar(candles, cfg):
    c_cfg = cfg["compressao"]
    vazio = {"pontuacao": 0.0, "direcao": None, "squeeze": False, "resumo": "sem compressao relevante"}
    if len(candles) < max(c_cfg["periodo_bollinger"], c_cfg["periodo_keltner"]) + 60:
        return vazio

    fechos = fechamentos(candles)
    bb = bollinger(fechos, c_cfg["periodo_bollinger"], c_cfg["desvios"])
    kc = keltner(candles, c_cfg["periodo_keltner"], c_cfg["multiplicador_keltner"])
    if not bb or not kc:
        return vazio

    larguras = largura_bollinger_serie(fechos, c_cfg["periodo_bollinger"], c_cfg["desvios"])
    historico = [l for l in larguras[-100:] if l is not None]
    percentil_atual = percentil(historico, bb["largura"]) if historico else None

    dentro_keltner = bb["superior"] < kc["superior"] and bb["inferior"] > kc["inferior"]
    squeeze = bool(
        dentro_keltner or (percentil_atual is not None and percentil_atual <= c_cfg["percentil_squeeze"])
    )

    spreads = [spread(c) for c in candles[-7:]]
    nr7 = spreads[-1] == min(spreads)

    serie_atr = [v for v in atr_serie(candles, 14) if v]
    razao_atr = None
    if len(serie_atr) >= 50:
        razao_atr = serie_atr[-1] / (sum(serie_atr[-50:]) / 50)

    notas = []
    pontuacao = 0.0
    if squeeze:
        pontuacao += 0.5
        if dentro_keltner:
            notas.append("squeeze: Bollinger dentro do Keltner")
        if percentil_atual is not None and percentil_atual <= c_cfg["percentil_squeeze"]:
            notas.append(f"largura de banda no percentil {percentil_atual:.0f} dos ultimos 100 candles")
    if nr7:
        pontuacao += 0.2
        notas.append("NR7: candle de menor amplitude das ultimas 7 barras")
    if razao_atr is not None and razao_atr <= 0.8:
        pontuacao += 0.2
        notas.append(f"ATR em {razao_atr:.2f}x a media de 50 candles")

    preco = fechos[-1]
    direcao = None
    if squeeze or nr7:
        if preco > bb["media"]:
            direcao = "compra"
        elif preco < bb["media"]:
            direcao = "venda"

    return {
        "pontuacao": round(min(1.0, pontuacao), 3),
        "direcao": direcao,
        "squeeze": squeeze,
        "nr7": nr7,
        "percentil_largura": round(percentil_atual, 1) if percentil_atual is not None else None,
        "razao_atr": round(razao_atr, 3) if razao_atr else None,
        "bollinger": {k: round(v, 10) for k, v in bb.items()},
        "resumo": "; ".join(notas) if notas else "sem compressao relevante",
    }
