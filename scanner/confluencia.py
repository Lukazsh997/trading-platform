"""Confluencia entre os modelos e veredito final: vale a pena comprar ali ou nao."""

from .indicadores import atr, ema, fechamentos

NOMES_MODELOS = {
    "wyckoff": "Wyckoff",
    "ict": "Smart Money Concepts (ICT)",
    "vsa": "VSA (volume x amplitude)",
    "perfil_volume": "Perfil de volume",
    "compressao": "Compressao de volatilidade",
    "contexto": "Contexto de tempo grafico maior",
}

VEREDITOS = {
    "comprar": "VALE A PENA COMPRAR",
    "preparar": "QUASE - ESPERAR O GATILHO",
    "neutro": "NAO VALE A PENA AGORA",
    "evitar": "NAO COMPRAR - PRESSAO VENDEDORA",
}


def analisar_contexto(candles_maior, cfg):
    """Vies do tempo grafico maior (padrao 1h) por cruzamento e inclinacao de EMAs."""
    ctx = cfg["contexto"]
    indisponivel = {"pontuacao": 0.0, "direcao": None, "disponivel": False,
                    "resumo": "contexto do tempo grafico maior indisponivel"}
    if not candles_maior or len(candles_maior) < ctx["ema_lenta"] + 5:
        return indisponivel
    fechos = fechamentos(candles_maior)
    rapida = ema(fechos, ctx["ema_rapida"])
    lenta = ema(fechos, ctx["ema_lenta"])
    if rapida is None or lenta is None:
        return indisponivel
    preco = fechos[-1]
    if rapida > lenta and preco > lenta:
        direcao, pontuacao = "compra", 0.7 if preco > rapida else 0.5
        resumo = f"{ctx['timeframe']} em alta (EMA{ctx['ema_rapida']} acima da EMA{ctx['ema_lenta']})"
    elif rapida < lenta and preco < lenta:
        direcao, pontuacao = "venda", 0.7 if preco < rapida else 0.5
        resumo = f"{ctx['timeframe']} em baixa (EMA{ctx['ema_rapida']} abaixo da EMA{ctx['ema_lenta']})"
    else:
        direcao, pontuacao = None, 0.0
        resumo = f"{ctx['timeframe']} sem direcao definida"
    return {"pontuacao": pontuacao, "direcao": direcao, "resumo": resumo,
            "ema_rapida": rapida, "ema_lenta": lenta}


def _completar_niveis(niveis, origem=None):
    """Calcula risco/retorno, risco percentual e marca a origem do plano."""
    if not niveis:
        return None
    if origem:
        niveis.setdefault("origem", origem)
    risco = abs(niveis["entrada"] - niveis["stop"])
    ganho = abs((niveis.get("alvo1") or niveis["entrada"]) - niveis["entrada"])
    niveis["risco_retorno"] = round(ganho / risco, 2) if risco else None
    if niveis.get("alvo2") and risco:
        niveis["risco_retorno_alvo2"] = round(abs(niveis["alvo2"] - niveis["entrada"]) / risco, 2)
    niveis["risco_percentual"] = (
        round(100 * risco / niveis["entrada"], 2) if niveis.get("entrada") else None
    )
    niveis["melhor_risco_retorno"] = max(
        [v for v in (niveis.get("risco_retorno"), niveis.get("risco_retorno_alvo2")) if v is not None],
        default=None,
    )
    return niveis


def _niveis_de_reserva(candles, leituras):
    """Quando Wyckoff nao entrega niveis, usa zona do SMC ou perfil de volume."""
    preco = candles[-1]["close"]
    valor_atr = atr(candles, 14) or (preco * 0.004)
    ict = leituras.get("ict") or {}
    for bloco in reversed(ict.get("order_blocks") or []):
        if bloco["tipo"] == "compra" and bloco["de"] <= preco <= bloco["ate"]:
            return {
                "entrada": preco,
                "stop": bloco["de"] - 0.3 * valor_atr,
                "alvo1": preco + 2.0 * (preco - bloco["de"] + 0.3 * valor_atr),
                "alvo2": None,
                "origem": "order block de compra",
            }
    perfil = leituras.get("perfil_volume") or {}
    if perfil.get("val") and perfil.get("vah"):
        stop = perfil["val"] - 0.5 * valor_atr
        # evita stop absurdo quando a area de valor esta muito longe do preco atual
        if preco - stop <= 3.0 * valor_atr and perfil["vah"] > preco:
            return {
                "entrada": preco,
                "stop": stop,
                "alvo1": perfil["vah"],
                "alvo2": perfil.get("lvn_acima"),
                "origem": "area de valor",
            }
    return {
        "entrada": preco,
        "stop": preco - 1.5 * valor_atr,
        "alvo1": preco + 3.0 * valor_atr,
        "alvo2": None,
        "origem": "ATR",
    }


def avaliar(candles, leituras, cfg):
    """Combina as leituras dos modelos em um score 0-100 e um veredito."""
    pesos = {}
    for chave in ("wyckoff", "ict", "vsa", "perfil_volume", "compressao", "contexto"):
        secao = cfg.get(chave) or {}
        leitura = leituras.get(chave)
        if not secao.get("ativo", True) or leitura is None:
            continue
        # um modelo sem dados (ex.: tempo grafico maior indisponivel) nao entra no
        # denominador para nao diluir o score dos modelos que puderam ser lidos
        if leitura.get("disponivel") is False:
            continue
        pesos[chave] = float(secao.get("peso", 1.0))

    soma = {"compra": 0.0, "venda": 0.0}
    a_favor_compra, a_favor_venda = [], []
    for chave, peso in pesos.items():
        leitura = leituras.get(chave) or {}
        direcao = leitura.get("direcao")
        pontuacao = float(leitura.get("pontuacao") or 0.0)
        if not direcao or pontuacao <= 0:
            continue
        soma[direcao] += peso * pontuacao
        item = {
            "modelo": chave,
            "nome": NOMES_MODELOS[chave],
            "peso": peso,
            "pontuacao": round(pontuacao, 3),
            "contribuicao": round(peso * pontuacao, 3),
            "resumo": leitura.get("resumo", ""),
        }
        (a_favor_compra if direcao == "compra" else a_favor_venda).append(item)

    peso_total = sum(pesos.values()) or 1.0
    score_compra = 100.0 * soma["compra"] / peso_total
    score_venda = 100.0 * soma["venda"] / peso_total

    if score_compra >= score_venda:
        direcao, score, a_favor, contra = "compra", score_compra, a_favor_compra, a_favor_venda
    else:
        direcao, score, a_favor, contra = "venda", score_venda, a_favor_venda, a_favor_compra

    wyck = leituras.get("wyckoff") or {}
    niveis = wyck.get("niveis")
    if niveis:
        niveis = _completar_niveis(dict(niveis), "faixa de Wyckoff")

    alertas_cfg = cfg["alertas"]
    minimo = alertas_cfg["score_minimo"]
    forte = alertas_cfg["score_forte"]

    if direcao == "compra" and score >= minimo and not niveis:
        # sem faixa de Wyckoff: usa order block, area de valor ou ATR como plano
        niveis = _completar_niveis(_niveis_de_reserva(candles, leituras))

    ressalvas = []
    eventos_wyckoff = {e["tipo"] for e in wyck.get("eventos", [])}
    wyckoff_de_compra = (wyck.get("direcao") == "compra") or bool(
        eventos_wyckoff & {"spring", "teste_apos_spring", "sos", "lps"}
    )
    tem_faixa = bool(wyck.get("faixa"))

    if not tem_faixa:
        ressalvas.append("sem faixa de lateralizacao clara - a leitura de Wyckoff nao se aplica")
    elif wyck.get("faixa", {}).get("volume_secando") is False:
        ressalvas.append("volume ainda nao secou dentro da faixa (Fase B pode se estender)")
    if niveis and niveis.get("risco_retorno") is not None and niveis["risco_retorno"] < 1.5:
        extra = (
            f", {niveis['risco_retorno_alvo2']}:1 na projecao da faixa"
            if niveis.get("risco_retorno_alvo2")
            else ""
        )
        ressalvas.append(
            f"risco/retorno apertado ({niveis['risco_retorno']}:1 ate a borda da faixa{extra})"
        )
    if niveis and (niveis.get("distancia_entrada_atr") or 0) >= 1.2:
        ressalvas.append(
            f"preco a {niveis['distancia_entrada_atr']}x ATR da entrada ideal "
            f"({niveis['entrada_ideal']:.6g}) - comprar aqui piora o risco"
        )
    for item in contra:
        ressalvas.append(f"{item['nome']} aponta para o lado oposto: {item['resumo']}")

    if direcao == "compra" and score >= forte and wyckoff_de_compra and len(a_favor) >= 2:
        veredito = "comprar"
    elif direcao == "compra" and score >= minimo:
        veredito = "preparar"
    elif direcao == "venda" and score >= minimo:
        veredito = "evitar"
    else:
        veredito = "neutro"

    melhor_rr = (niveis or {}).get("melhor_risco_retorno")
    if veredito == "comprar" and melhor_rr is not None and melhor_rr < 1.2:
        veredito = "preparar"
        ressalvas.append("rebaixado para espera: nenhum alvo oferece 1,2:1 de risco/retorno")
    if veredito == "comprar" and (niveis or {}).get("distancia_entrada_atr", 0) >= 2.0:
        veredito = "preparar"
        ressalvas.append("rebaixado para espera: o preco ja se afastou da zona de entrada")

    gatilho = None
    if tem_faixa and veredito in ("preparar", "comprar"):
        faixa = wyck["faixa"]
        if "spring" in eventos_wyckoff and "teste_apos_spring" not in eventos_wyckoff:
            gatilho = "aguardar o teste do spring com volume abaixo de 0,75x a media"
        elif "teste_apos_spring" in eventos_wyckoff:
            gatilho = f"entrada valida enquanto o preco segurar acima de {faixa['fundo']:.6g}"
        elif "sos" in eventos_wyckoff:
            gatilho = f"comprar o recuo (LPS) proximo de {faixa['topo']:.6g}"
        else:
            gatilho = (
                f"aguardar spring abaixo de {faixa['fundo']:.6g} com retorno para dentro, "
                f"ou fechamento acima de {faixa['topo']:.6g} com volume acima de "
                f"{cfg['wyckoff']['volume_sos_minimo']}x a media"
            )

    return {
        "direcao": direcao if score > 0 else None,
        "score": round(score, 1),
        "score_compra": round(score_compra, 1),
        "score_venda": round(score_venda, 1),
        "veredito": veredito,
        "veredito_texto": VEREDITOS[veredito],
        "a_favor": sorted(a_favor, key=lambda x: x["contribuicao"], reverse=True),
        "contra": sorted(contra, key=lambda x: x["contribuicao"], reverse=True),
        "ressalvas": ressalvas,
        "niveis": niveis,
        "gatilho": gatilho,
    }
