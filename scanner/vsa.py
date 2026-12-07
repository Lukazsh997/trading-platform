"""VSA - Volume Spread Analysis (Tom Williams): leitura barra a barra de esforco x resultado."""

from .indicadores import fechamento_relativo, media_volume, spread

ROTULOS = {
    "sem_oferta": "Barra sem oferta (no supply) - vendedores ausentes",
    "sem_demanda": "Barra sem demanda (no demand) - compradores ausentes",
    "volume_de_parada": "Volume de parada (stopping volume) - absorcao na baixa",
    "climax_de_compra": "Climax de compra - distribuicao na alta",
    "barra_de_forca": "Barra de forca com volume (demanda entrando)",
    "barra_de_fraqueza": "Barra de fraqueza com volume (oferta entrando)",
    "esforco_sem_resultado": "Esforco sem resultado - volume alto e amplitude minima",
    "upthrust_vsa": "Upthrust bar - nova maxima rejeitada com volume",
}


def analisar(candles, cfg):
    v = cfg["vsa"]
    vazio = {"pontuacao": 0.0, "direcao": None, "sinais": [], "resumo": "sem leitura de VSA"}
    periodo = v["periodo_media"]
    if len(candles) < periodo + 12:
        return vazio

    recentes = cfg["varredura"]["candles_recentes_para_eventos"]
    inicio = max(periodo, len(candles) - min(recentes, 8))
    sinais = []

    for i in range(inicio, len(candles)):
        c = candles[i]
        anteriores = candles[i - periodo : i]
        if not anteriores:
            continue
        media_spread = sum(spread(x) for x in anteriores) / len(anteriores)
        mv = media_volume(candles, periodo, ate=i)
        if media_spread <= 0 or mv <= 0:
            continue
        rel_spread = spread(c) / media_spread
        rel_volume = c["volume"] / mv
        fecho = fechamento_relativo(c)
        subiu = c["close"] > c["open"]
        nova_maxima = c["high"] >= max(x["high"] for x in candles[max(0, i - 10) : i] or [c])

        achados = []
        if subiu and rel_spread <= v["spread_estreito"] and rel_volume <= v["volume_baixo"]:
            achados.append(("sem_demanda", "venda", 0.45 + 0.3 * (1 - rel_volume)))
        if not subiu and rel_spread <= v["spread_estreito"] and rel_volume <= v["volume_baixo"]:
            achados.append(("sem_oferta", "compra", 0.45 + 0.3 * (1 - rel_volume)))
        if rel_volume >= v["volume_climax"] and fecho >= 0.6 and not subiu:
            achados.append(("volume_de_parada", "compra", min(1.0, 0.55 + 0.2 * rel_volume / 3 + 0.25 * fecho)))
        if rel_volume >= v["volume_climax"] and fecho <= 0.4 and subiu:
            achados.append(("climax_de_compra", "venda", min(1.0, 0.55 + 0.2 * rel_volume / 3 + 0.25 * (1 - fecho))))
        if rel_volume >= 1.5 and rel_spread >= 1.3 and fecho >= 0.75:
            achados.append(("barra_de_forca", "compra", min(1.0, 0.5 + 0.25 * rel_spread / 2 + 0.25 * fecho)))
        if rel_volume >= 1.5 and rel_spread >= 1.3 and fecho <= 0.25:
            achados.append(("barra_de_fraqueza", "venda", min(1.0, 0.5 + 0.25 * rel_spread / 2 + 0.25 * (1 - fecho))))
        if rel_volume >= v["volume_climax"] and rel_spread <= 0.6:
            achados.append(("esforco_sem_resultado", None, 0.4))
        if nova_maxima and rel_spread >= 1.2 and rel_volume >= 1.3 and fecho <= 0.3:
            achados.append(("upthrust_vsa", "venda", min(1.0, 0.55 + 0.45 * (1 - fecho))))

        for tipo, direcao, forca in achados:
            sinais.append({
                "tipo": tipo,
                "rotulo": ROTULOS[tipo],
                "direcao": direcao,
                "forca": round(min(1.0, forca), 3),
                "indice": i,
                "tempo": c["open_time"],
                "volume_relativo": round(rel_volume, 2),
                "spread_relativo": round(rel_spread, 2),
            })

    if not sinais:
        return vazio

    melhores = {}
    for s in sinais:
        atual = melhores.get(s["tipo"])
        if atual is None or (s["indice"], s["forca"]) > (atual["indice"], atual["forca"]):
            melhores[s["tipo"]] = s
    sinais = sorted(melhores.values(), key=lambda s: s["indice"])

    compra = sum(s["forca"] for s in sinais if s["direcao"] == "compra")
    venda = sum(s["forca"] for s in sinais if s["direcao"] == "venda")
    direcao = None
    bruto = 0.0
    if compra > venda and compra > 0:
        direcao, bruto = "compra", compra
    elif venda > compra and venda > 0:
        direcao, bruto = "venda", venda

    pontuacao = min(1.0, bruto / 1.5) if direcao else 0.0
    rotulos = [s["rotulo"] for s in sinais if direcao is None or s["direcao"] in (direcao, None)]
    return {
        "pontuacao": round(pontuacao, 3),
        "direcao": direcao,
        "sinais": sinais,
        "resumo": "; ".join(rotulos[:3]) if rotulos else "sem leitura de VSA",
    }
