"""Modelo principal: faixa de negociacao (trading range) e eventos de Wyckoff.

Deteta lateralizacao, classifica a fase (A a E) e procura os eventos classicos:
spring/shakeout, teste, upthrust (UTAD), SOS/JOC, SOW e LPS/LPSY.
"""

from .indicadores import (
    atr,
    fechamento_relativo,
    inclinacao,
    media_volume,
    quantil,
    spread,
)

NOMES_EVENTOS = {
    "spring": "Spring (varrida do fundo da faixa)",
    "teste_apos_spring": "Teste do spring com volume baixo",
    "upthrust": "Upthrust / UTAD (varrida do topo)",
    "sos": "SOS - rompimento de alta com volume",
    "sow": "SOW - rompimento de baixa com volume",
    "lps": "LPS - ultimo ponto de suporte apos o rompimento",
    "lpsy": "LPSY - ultimo ponto de oferta apos o rompimento",
}

FASES = {
    "A": "Fase A - parada da tendencia anterior",
    "B": "Fase B - construcao da causa (acumulo/distribuicao)",
    "C": "Fase C - teste final (spring / upthrust)",
    "D": "Fase D - saida da faixa a favor do lado dominante",
    "E": "Fase E - tendencia fora da faixa",
}


def _contar_toques(seg, nivel, altura, acima=True, zona=0.15):
    """Toques agrupados: candles consecutivos na zona contam como um unico toque."""
    toques = 0
    dentro = False
    for c in seg:
        if acima:
            na_zona = c["high"] >= nivel - zona * altura
        else:
            na_zona = c["low"] <= nivel + zona * altura
        if na_zona and not dentro:
            toques += 1
            dentro = True
        elif not na_zona:
            dentro = False
    return toques


def _avaliar_janela(candles, janela, valor_atr, w):
    if len(candles) < janela + 20 or not valor_atr:
        return None
    seg = candles[-janela:]
    maximas = [c["high"] for c in seg]
    minimas = [c["low"] for c in seg]
    fechos = [c["close"] for c in seg]
    volumes = [c["volume"] for c in seg]

    topo = quantil(maximas, 0.93)
    fundo = quantil(minimas, 0.07)
    if topo is None or fundo is None:
        return None
    altura = topo - fundo
    if altura <= 0:
        return None
    meio = (topo + fundo) / 2.0
    largura_atr = altura / valor_atr
    largura_pct = altura / meio if meio else 1.0

    contencao = sum(1 for f in fechos if fundo <= f <= topo) / len(fechos)
    toques_topo = _contar_toques(seg, topo, altura, acima=True)
    toques_fundo = _contar_toques(seg, fundo, altura, acima=False)

    terco = max(3, janela // 3)
    vol_inicio = sum(volumes[:terco]) / terco
    vol_fim = sum(volumes[-terco:]) / terco
    razao_volume = (vol_fim / vol_inicio) if vol_inicio else 1.0
    tendencia_volume = inclinacao(volumes)

    if contencao < w["contencao_minima"]:
        return None
    if not (w["largura_minima_atr"] <= largura_atr <= w["largura_maxima_atr"]):
        return None
    if largura_pct > w["largura_maxima_percentual"]:
        return None
    if toques_topo < w["toques_minimos_por_lado"] or toques_fundo < w["toques_minimos_por_lado"]:
        return None

    secagem = max(0.0, min(1.0, (w["fator_secagem_volume"] * 1.6 - razao_volume) / w["fator_secagem_volume"]))
    pontos_toques = min(1.0, (toques_topo + toques_fundo) / 8.0)
    pontos_duracao = min(1.0, janela / 80.0)
    centro = 1.0 - min(1.0, abs(largura_atr - 4.5) / 6.0)
    qualidade = (
        35 * contencao + 25 * secagem + 20 * pontos_toques + 10 * pontos_duracao + 10 * centro
    )

    return {
        "janela": janela,
        "topo": topo,
        "fundo": fundo,
        "altura": altura,
        "topo_absoluto": max(maximas),
        "fundo_absoluto": min(minimas),
        "largura_atr": largura_atr,
        "largura_percentual": largura_pct,
        "contencao": contencao,
        "toques_topo": toques_topo,
        "toques_fundo": toques_fundo,
        "razao_volume": razao_volume,
        "tendencia_volume": tendencia_volume,
        "volume_secando": razao_volume <= w["fator_secagem_volume"],
        "qualidade": qualidade,
        "inicio_tempo": seg[0]["open_time"],
        "fim_tempo": seg[-1]["open_time"],
        "indice_inicio": len(candles) - janela,
    }


def _tendencia_anterior(candles, faixa):
    inicio = faixa["indice_inicio"]
    comprimento = max(18, faixa["janela"] // 2)
    anterior = candles[max(0, inicio - comprimento) : inicio]
    if len(anterior) < 8:
        return "neutro", 0.0
    variacao = (anterior[-1]["close"] - anterior[0]["close"]) / anterior[0]["close"]
    if variacao <= -0.015:
        return "acumulacao", variacao
    if variacao >= 0.015:
        return "distribuicao", variacao
    return "neutro", variacao


def _eventos(candles, faixa, w, recentes):
    topo, fundo, altura = faixa["topo"], faixa["fundo"], faixa["altura"]
    eventos = []
    inicio = max(faixa["indice_inicio"] + 2, len(candles) - recentes)
    spring_indice, spring_minima = None, None
    sos_indice, sow_indice = None, None

    for i in range(faixa["indice_inicio"], len(candles)):
        c = candles[i]
        mv = media_volume(candles, w.get("periodo_volume", 20), ate=i) or c["volume"]
        vol_rel = c["volume"] / mv if mv else 1.0
        pen_baixo = (fundo - c["low"]) / altura
        pen_alto = (c["high"] - topo) / altura
        minimas_antes = [x["low"] for x in candles[faixa["indice_inicio"] : i]]
        maximas_antes = [x["high"] for x in candles[faixa["indice_inicio"] : i]]
        recente = i >= inicio

        # --- Spring / shakeout: varre o fundo e volta para dentro da faixa
        if (
            pen_baixo >= w["penetracao_minima_spring"]
            and fundo < c["close"] <= topo
            and (not minimas_antes or c["low"] <= min(minimas_antes))
        ):
            spring_indice, spring_minima = i, c["low"]
            if recente:
                forca = min(
                    1.0,
                    0.45
                    + 0.9 * min(pen_baixo, 0.5)
                    + 0.3 * max(0.0, fechamento_relativo(c) - 0.5)
                    + 0.1 * min(vol_rel / 2.0, 1.0),
                )
                eventos.append(
                    {
                        "tipo": "spring",
                        "indice": i,
                        "tempo": c["open_time"],
                        "direcao": "compra",
                        "forca": round(forca, 3),
                        "volume_relativo": round(vol_rel, 2),
                        "detalhe": f"furou o fundo em {pen_baixo*100:.1f}% da faixa e fechou dentro",
                    }
                )

        # --- Teste do spring: volta ao fundo com volume menor, sem perder a minima
        if (
            recente
            and spring_indice is not None
            and 0 < i - spring_indice <= 8
            and c["low"] <= fundo + 0.30 * altura
            and c["low"] >= spring_minima
            and c["close"] > fundo
            and vol_rel <= w["volume_teste_maximo"]
        ):
            forca = min(1.0, 0.55 + 0.45 * (1.0 - vol_rel))
            eventos.append(
                {
                    "tipo": "teste_apos_spring",
                    "indice": i,
                    "tempo": c["open_time"],
                    "direcao": "compra",
                    "forca": round(forca, 3),
                    "volume_relativo": round(vol_rel, 2),
                    "detalhe": f"reteste do fundo com {vol_rel:.2f}x o volume medio, sem perder a minima do spring",
                }
            )

        # --- Upthrust / UTAD: varre o topo e volta para dentro
        if (
            pen_alto >= w["penetracao_minima_spring"]
            and fundo <= c["close"] < topo
            and (not maximas_antes or c["high"] >= max(maximas_antes))
        ):
            if recente:
                forca = min(
                    1.0,
                    0.45
                    + 0.9 * min(pen_alto, 0.5)
                    + 0.3 * max(0.0, 0.5 - fechamento_relativo(c))
                    + 0.1 * min(vol_rel / 2.0, 1.0),
                )
                eventos.append(
                    {
                        "tipo": "upthrust",
                        "indice": i,
                        "tempo": c["open_time"],
                        "direcao": "venda",
                        "forca": round(forca, 3),
                        "volume_relativo": round(vol_rel, 2),
                        "detalhe": f"furou o topo em {pen_alto*100:.1f}% da faixa e fechou dentro",
                    }
                )

        # --- SOS / SOW: rompimento com volume
        if c["close"] > topo + 0.08 * altura and vol_rel >= w["volume_sos_minimo"]:
            sos_indice = i
            if recente:
                eventos.append(
                    {
                        "tipo": "sos",
                        "indice": i,
                        "tempo": c["open_time"],
                        "direcao": "compra",
                        "forca": round(min(1.0, 0.5 + 0.25 * min(vol_rel / 2.0, 1.0) + 0.25 * fechamento_relativo(c)), 3),
                        "volume_relativo": round(vol_rel, 2),
                        "detalhe": f"fechou acima do topo com {vol_rel:.2f}x o volume medio",
                    }
                )
        if c["close"] < fundo - 0.08 * altura and vol_rel >= w["volume_sos_minimo"]:
            sow_indice = i
            if recente:
                eventos.append(
                    {
                        "tipo": "sow",
                        "indice": i,
                        "tempo": c["open_time"],
                        "direcao": "venda",
                        "forca": round(min(1.0, 0.5 + 0.25 * min(vol_rel / 2.0, 1.0) + 0.25 * (1 - fechamento_relativo(c))), 3),
                        "volume_relativo": round(vol_rel, 2),
                        "detalhe": f"fechou abaixo do fundo com {vol_rel:.2f}x o volume medio",
                    }
                )

        # --- LPS / LPSY: recuo ao limite rompido, segurando, com volume fraco
        if (
            recente
            and sos_indice is not None
            and i > sos_indice
            and c["low"] <= topo + 0.12 * altura
            and c["close"] > topo - 0.05 * altura
            and vol_rel <= 1.0
        ):
            eventos.append(
                {
                    "tipo": "lps",
                    "indice": i,
                    "tempo": c["open_time"],
                    "direcao": "compra",
                    "forca": round(min(1.0, 0.5 + 0.4 * (1.0 - vol_rel)), 3),
                    "volume_relativo": round(vol_rel, 2),
                    "detalhe": "recuo ao topo rompido segurando com volume fraco",
                }
            )
        if (
            recente
            and sow_indice is not None
            and i > sow_indice
            and c["high"] >= fundo - 0.12 * altura
            and c["close"] < fundo + 0.05 * altura
            and vol_rel <= 1.0
        ):
            eventos.append(
                {
                    "tipo": "lpsy",
                    "indice": i,
                    "tempo": c["open_time"],
                    "direcao": "venda",
                    "forca": round(min(1.0, 0.5 + 0.4 * (1.0 - vol_rel)), 3),
                    "volume_relativo": round(vol_rel, 2),
                    "detalhe": "recuo ao fundo rompido segurando com volume fraco",
                }
            )

    # mantem o evento mais forte de cada tipo
    melhores = {}
    for ev in eventos:
        atual = melhores.get(ev["tipo"])
        if atual is None or (ev["indice"], ev["forca"]) > (atual["indice"], atual["forca"]):
            melhores[ev["tipo"]] = ev
    return sorted(melhores.values(), key=lambda e: e["indice"]), spring_minima


def _classificar_fase(faixa, tipos, candles):
    preco = candles[-1]["close"]
    topo, fundo, altura = faixa["topo"], faixa["fundo"], faixa["altura"]
    if preco > topo + 1.0 * altura or preco < fundo - 1.0 * altura:
        return "E"
    if "sos" in tipos or "sow" in tipos or "lps" in tipos or "lpsy" in tipos:
        return "D"
    if "spring" in tipos or "upthrust" in tipos or "teste_apos_spring" in tipos:
        return "C"
    if faixa["janela"] >= 36 and (faixa["toques_topo"] + faixa["toques_fundo"]) >= 5:
        return "B"
    return "A"


def analisar(candles, cfg):
    """Retorna a leitura de Wyckoff do ativo no timeframe recebido."""
    w = cfg["wyckoff"]
    recentes = cfg["varredura"]["candles_recentes_para_eventos"]
    vazio = {"faixa": None, "fase": None, "eventos": [], "pontuacao": 0.0, "direcao": None,
             "bias": "neutro", "niveis": None, "resumo": "sem faixa de negociacao identificada"}
    if len(candles) < 60:
        return vazio
    valor_atr = atr(candles, 14)
    if not valor_atr:
        return vazio

    melhor = None
    for janela in w["janelas"]:
        faixa = _avaliar_janela(candles, janela, valor_atr, w)
        if faixa and (melhor is None or faixa["qualidade"] > melhor["qualidade"]):
            melhor = faixa
    if not melhor:
        return vazio

    bias, variacao_anterior = _tendencia_anterior(candles, melhor)
    eventos, spring_minima = _eventos(candles, melhor, w, recentes)
    tipos = {e["tipo"] for e in eventos}
    fase = _classificar_fase(melhor, tipos, candles)

    compra = sum(e["forca"] for e in eventos if e["direcao"] == "compra")
    venda = sum(e["forca"] for e in eventos if e["direcao"] == "venda")
    if bias == "acumulacao":
        compra *= 1.25
    elif bias == "distribuicao":
        venda *= 1.25

    direcao = None
    bruto = 0.0
    if compra > venda and compra > 0:
        direcao, bruto = "compra", compra
    elif venda > compra and venda > 0:
        direcao, bruto = "venda", venda

    base_faixa = min(1.0, melhor["qualidade"] / 85.0)
    pontuacao = min(1.0, 0.35 * base_faixa + 0.65 * min(1.0, bruto / 1.6)) if direcao else 0.18 * base_faixa

    preco = candles[-1]["close"]
    niveis = None
    if direcao == "compra":
        referencia = spring_minima if spring_minima is not None else melhor["fundo_absoluto"]
        stop = min(referencia, melhor["fundo"]) - 0.35 * valor_atr
        niveis = {
            "entrada": preco,
            "entrada_ideal": melhor["fundo"] + 0.12 * melhor["altura"],
            "stop": stop,
            "alvo1": melhor["topo"],
            "alvo2": melhor["topo"] + melhor["altura"],
        }
    elif direcao == "venda":
        referencia = melhor["topo_absoluto"]
        stop = max(referencia, melhor["topo"]) + 0.35 * valor_atr
        niveis = {
            "entrada": preco,
            "entrada_ideal": melhor["topo"] - 0.12 * melhor["altura"],
            "stop": stop,
            "alvo1": melhor["fundo"],
            "alvo2": melhor["fundo"] - melhor["altura"],
        }
    if niveis:
        risco = abs(niveis["entrada"] - niveis["stop"])
        ganho = abs(niveis["alvo1"] - niveis["entrada"])
        ganho2 = abs(niveis["alvo2"] - niveis["entrada"])
        niveis["risco_retorno"] = round(ganho / risco, 2) if risco else None
        niveis["risco_retorno_alvo2"] = round(ganho2 / risco, 2) if risco else None
        niveis["distancia_entrada_atr"] = round(
            abs(preco - niveis["entrada_ideal"]) / valor_atr, 2
        )

    nomes = [NOMES_EVENTOS.get(e["tipo"], e["tipo"]) for e in eventos]
    resumo = (
        f"{FASES[fase]}; faixa de {melhor['janela']} candles "
        f"({melhor['largura_percentual']*100:.2f}% de largura, {melhor['largura_atr']:.1f}x ATR), "
        f"volume {'secando' if melhor['volume_secando'] else 'estavel'}"
    )
    if nomes:
        resumo += "; " + ", ".join(nomes)

    return {
        "faixa": melhor,
        "fase": fase,
        "fase_nome": FASES[fase],
        "eventos": eventos,
        "bias": bias,
        "variacao_anterior": round(variacao_anterior * 100, 2),
        "pontuacao": round(pontuacao, 3),
        "direcao": direcao,
        "niveis": niveis,
        "resumo": resumo,
    }
