"""Perfil de volume aproximado a partir de candles (POC, area de valor, HVN/LVN) e VWAP."""

from .indicadores import vwap


def _construir_perfil(candles, faixas):
    alto = max(c["high"] for c in candles)
    baixo = min(c["low"] for c in candles)
    if alto <= baixo:
        return None
    passo = (alto - baixo) / faixas
    histograma = [0.0] * faixas

    for c in candles:
        inferior = max(0, min(faixas - 1, int((c["low"] - baixo) / passo)))
        superior = max(0, min(faixas - 1, int((c["high"] - baixo) / passo)))
        n = superior - inferior + 1
        if n <= 0:
            continue
        # distribui o volume do candle entre as faixas que ele cobre,
        # com peso maior no preco tipico (aproximacao de perfil intracandle)
        tipico = (c["high"] + c["low"] + c["close"]) / 3.0
        faixa_tipica = max(0, min(faixas - 1, int((tipico - baixo) / passo)))
        for b in range(inferior, superior + 1):
            peso = 1.0 + (1.0 if b == faixa_tipica else 0.0)
            histograma[b] += c["volume"] * peso / (n + 1.0)
    return {"baixo": baixo, "alto": alto, "passo": passo, "histograma": histograma}


def analisar(candles, cfg):
    p = cfg["perfil_volume"]
    vazio = {"pontuacao": 0.0, "direcao": None, "resumo": "sem perfil de volume", "perfil": None}
    quantidade = min(p["candles"], len(candles))
    if quantidade < 40:
        return vazio

    seg = candles[-quantidade:]
    estrutura = _construir_perfil(seg, p["faixas"])
    if not estrutura:
        return vazio

    histograma = estrutura["histograma"]
    baixo, passo = estrutura["baixo"], estrutura["passo"]
    total = sum(histograma)
    if total <= 0:
        return vazio

    indice_poc = max(range(len(histograma)), key=lambda b: histograma[b])
    poc = baixo + (indice_poc + 0.5) * passo

    # area de valor: expande a partir do POC ate cobrir a fracao configurada
    acumulado = histograma[indice_poc]
    esquerda = direita = indice_poc
    alvo = total * p["area_valor"]
    while acumulado < alvo and (esquerda > 0 or direita < len(histograma) - 1):
        candidato_esq = histograma[esquerda - 1] if esquerda > 0 else -1
        candidato_dir = histograma[direita + 1] if direita < len(histograma) - 1 else -1
        if candidato_dir >= candidato_esq:
            direita += 1
            acumulado += histograma[direita]
        else:
            esquerda -= 1
            acumulado += histograma[esquerda]
    val = baixo + esquerda * passo
    vah = baixo + (direita + 1) * passo

    preco = candles[-1]["close"]
    media_hist = total / len(histograma)
    lvns = [baixo + (b + 0.5) * passo for b, v in enumerate(histograma) if v < 0.35 * media_hist]
    lvn_acima = min([l for l in lvns if l > preco], default=None)
    lvn_abaixo = max([l for l in lvns if l < preco], default=None)
    preco_vwap = vwap(seg)

    dentro = val <= preco <= vah
    largura_va = vah - val
    posicao_va = (preco - val) / largura_va if largura_va else 0.5

    direcao = None
    pontuacao = 0.0
    notas = []
    if dentro:
        notas.append("preco dentro da area de valor (mercado equilibrado)")
        if posicao_va <= 0.25:
            direcao, pontuacao = "compra", 0.45
            notas.append("na borda inferior da area de valor (VAL)")
        elif posicao_va >= 0.75:
            direcao, pontuacao = "venda", 0.45
            notas.append("na borda superior da area de valor (VAH)")
        else:
            notas.append("proximo do POC")
            pontuacao = 0.15
    else:
        if preco > vah:
            direcao, pontuacao = "compra", 0.55
            notas.append("aceitacao acima da area de valor (VAH rompido)")
        else:
            direcao, pontuacao = "venda", 0.55
            notas.append("aceitacao abaixo da area de valor (VAL rompido)")

    if preco_vwap:
        if preco > preco_vwap and direcao == "compra":
            pontuacao += 0.15
            notas.append("acima da VWAP")
        elif preco < preco_vwap and direcao == "venda":
            pontuacao += 0.15
            notas.append("abaixo da VWAP")

    return {
        "pontuacao": round(min(1.0, pontuacao), 3),
        "direcao": direcao,
        "poc": poc,
        "vah": vah,
        "val": val,
        "vwap": preco_vwap,
        "lvn_acima": lvn_acima,
        "lvn_abaixo": lvn_abaixo,
        "dentro_area_valor": dentro,
        "posicao_area_valor": round(posicao_va, 3),
        "perfil": {"baixo": baixo, "passo": passo, "histograma": [round(v, 4) for v in histograma]},
        "resumo": "; ".join(notas),
    }
