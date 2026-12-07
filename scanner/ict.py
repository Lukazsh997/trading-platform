"""Smart Money Concepts / ICT: estrutura, order blocks, FVG, varrida de liquidez e OTE."""

from .indicadores import atr, corpo, fechamento_relativo, pivos, spread

ROTULOS = {
    "ob_compra": "Order block de compra sendo mitigado",
    "ob_venda": "Order block de venda sendo mitigado",
    "fvg_compra": "Fair value gap de alta em reteste",
    "fvg_venda": "Fair value gap de baixa em reteste",
    "sweep_fundos": "Varrida de liquidez nos fundos (stop hunt)",
    "sweep_topos": "Varrida de liquidez nos topos (stop hunt)",
    "mss_alta": "Mudanca de estrutura para alta (MSS/CHoCH)",
    "mss_baixa": "Mudanca de estrutura para baixa (MSS/CHoCH)",
    "bos_alta": "Rompimento de estrutura de alta (BOS)",
    "bos_baixa": "Rompimento de estrutura de baixa (BOS)",
    "desconto": "Preco na zona de desconto do dealing range",
    "premio": "Preco na zona de premio do dealing range",
    "ote": "Preco na zona OTE (0,62 a 0,79)",
}


def _estrutura(candles, topos, fundos):
    if len(topos) < 2 or len(fundos) < 2:
        return {"tendencia": "indefinida", "eventos": []}
    t1, t2 = topos[-2]["preco"], topos[-1]["preco"]
    f1, f2 = fundos[-2]["preco"], fundos[-1]["preco"]
    if t2 > t1 and f2 > f1:
        tendencia = "alta"
    elif t2 < t1 and f2 < f1:
        tendencia = "baixa"
    else:
        tendencia = "lateral"

    eventos = []
    ultimo_topo = topos[-1]
    ultimo_fundo = fundos[-1]
    fechos_pos_topo = [c["close"] for c in candles[ultimo_topo["i"] + 1 :]]
    fechos_pos_fundo = [c["close"] for c in candles[ultimo_fundo["i"] + 1 :]]

    if fechos_pos_topo and max(fechos_pos_topo) > ultimo_topo["preco"]:
        eventos.append("bos_alta" if tendencia == "alta" else "mss_alta")
    if fechos_pos_fundo and min(fechos_pos_fundo) < ultimo_fundo["preco"]:
        eventos.append("bos_baixa" if tendencia == "baixa" else "mss_baixa")
    return {"tendencia": tendencia, "eventos": eventos,
            "ultimo_topo": ultimo_topo, "ultimo_fundo": ultimo_fundo}


def _fvgs(candles, valor_atr, deslocamento_min, limite=80):
    """Fair value gaps nao preenchidos nos ultimos candles."""
    inicio = max(2, len(candles) - limite)
    abertos = []
    for i in range(inicio, len(candles)):
        c0, c1, c2 = candles[i - 2], candles[i - 1], candles[i]
        if corpo(c1) < deslocamento_min * valor_atr:
            continue
        if c2["low"] > c0["high"]:
            zona = (c0["high"], c2["low"])
            preenchido = any(x["low"] <= zona[0] for x in candles[i + 1 :])
            if not preenchido:
                abertos.append({"tipo": "compra", "de": zona[0], "ate": zona[1], "indice": i})
        if c2["high"] < c0["low"]:
            zona = (c2["high"], c0["low"])
            preenchido = any(x["high"] >= zona[1] for x in candles[i + 1 :])
            if not preenchido:
                abertos.append({"tipo": "venda", "de": zona[0], "ate": zona[1], "indice": i})
    return abertos


def _order_blocks(candles, valor_atr, deslocamento_min, limite=80):
    """Ultimo candle contrario antes de um deslocamento; mantem os nao mitigados."""
    inicio = max(3, len(candles) - limite)
    blocos = []
    for i in range(inicio, len(candles)):
        c = candles[i]
        if corpo(c) < deslocamento_min * valor_atr:
            continue
        subindo = c["close"] > c["open"]
        for j in range(i - 1, max(i - 6, 0) - 1, -1):
            anterior = candles[j]
            contrario = (anterior["close"] < anterior["open"]) if subindo else (anterior["close"] > anterior["open"])
            if contrario:
                zona = (anterior["low"], anterior["high"])
                if subindo:
                    mitigado = any(x["low"] <= zona[0] for x in candles[i + 1 :])
                    if not mitigado:
                        blocos.append({"tipo": "compra", "de": zona[0], "ate": zona[1], "indice": j})
                else:
                    mitigado = any(x["high"] >= zona[1] for x in candles[i + 1 :])
                    if not mitigado:
                        blocos.append({"tipo": "venda", "de": zona[0], "ate": zona[1], "indice": j})
                break
    return blocos


def _varridas(candles, topos, fundos, tolerancia, recentes=10):
    """Topos/fundos iguais varridos por um pavio com fechamento de volta."""
    saida = []
    inicio = len(candles) - recentes
    if len(topos) >= 2:
        niveis = [t for t in topos if t["i"] < inicio]
        if len(niveis) >= 2:
            a, b = niveis[-1]["preco"], niveis[-2]["preco"]
            if abs(a - b) <= tolerancia:
                nivel = max(a, b)
                for i in range(max(0, inicio), len(candles)):
                    c = candles[i]
                    if c["high"] > nivel and c["close"] < nivel:
                        saida.append({"tipo": "sweep_topos", "indice": i, "nivel": nivel,
                                      "forca": min(1.0, 0.5 + 0.5 * (1 - fechamento_relativo(c)))})
                        break
    if len(fundos) >= 2:
        niveis = [f for f in fundos if f["i"] < inicio]
        if len(niveis) >= 2:
            a, b = niveis[-1]["preco"], niveis[-2]["preco"]
            if abs(a - b) <= tolerancia:
                nivel = min(a, b)
                for i in range(max(0, inicio), len(candles)):
                    c = candles[i]
                    if c["low"] < nivel and c["close"] > nivel:
                        saida.append({"tipo": "sweep_fundos", "indice": i, "nivel": nivel,
                                      "forca": min(1.0, 0.5 + 0.5 * fechamento_relativo(c))})
                        break
    return saida


def analisar(candles, cfg):
    i_cfg = cfg["ict"]
    vazio = {"pontuacao": 0.0, "direcao": None, "sinais": [], "resumo": "sem leitura de SMC",
             "fvgs": [], "order_blocks": [], "dealing_range": None}
    if len(candles) < 60:
        return vazio
    valor_atr = atr(candles, 14)
    if not valor_atr:
        return vazio

    topos, fundos = pivos(candles, i_cfg["fractal"])
    estrutura = _estrutura(candles, topos, fundos)
    fvgs = _fvgs(candles, valor_atr, i_cfg["deslocamento_minimo_atr"])
    blocos = _order_blocks(candles, valor_atr, i_cfg["deslocamento_minimo_atr"])
    varridas = _varridas(candles, topos, fundos, i_cfg["tolerancia_liquidez_atr"] * valor_atr)

    preco = candles[-1]["close"]
    janela = candles[-60:]
    alto = max(c["high"] for c in janela)
    baixo = min(c["low"] for c in janela)
    amplitude = alto - baixo
    posicao = (preco - baixo) / amplitude if amplitude else 0.5
    dealing_range = {"alto": alto, "baixo": baixo, "posicao": round(posicao, 3),
                     "zona": "desconto" if posicao < 0.5 else "premio"}

    sinais = []
    pontos_compra = 0.0
    pontos_venda = 0.0

    for ev in estrutura["eventos"]:
        peso = 0.5 if ev.startswith("bos") else 0.7
        sinais.append({"tipo": ev, "rotulo": ROTULOS[ev], "forca": peso,
                       "direcao": "compra" if ev.endswith("alta") else "venda"})
        if ev.endswith("alta"):
            pontos_compra += peso
        else:
            pontos_venda += peso

    for v in varridas:
        direcao = "compra" if v["tipo"] == "sweep_fundos" else "venda"
        sinais.append({"tipo": v["tipo"], "rotulo": ROTULOS[v["tipo"]], "forca": v["forca"],
                       "direcao": direcao, "nivel": v["nivel"]})
        if direcao == "compra":
            pontos_compra += v["forca"]
        else:
            pontos_venda += v["forca"]

    for bloco in blocos[-4:]:
        dentro = bloco["de"] <= preco <= bloco["ate"]
        if not dentro:
            continue
        chave = "ob_compra" if bloco["tipo"] == "compra" else "ob_venda"
        sinais.append({"tipo": chave, "rotulo": ROTULOS[chave], "forca": 0.7,
                       "direcao": bloco["tipo"], "zona": [bloco["de"], bloco["ate"]]})
        if bloco["tipo"] == "compra":
            pontos_compra += 0.7
        else:
            pontos_venda += 0.7

    for gap in fvgs[-4:]:
        dentro = gap["de"] <= preco <= gap["ate"]
        if not dentro:
            continue
        chave = "fvg_compra" if gap["tipo"] == "compra" else "fvg_venda"
        sinais.append({"tipo": chave, "rotulo": ROTULOS[chave], "forca": 0.5,
                       "direcao": gap["tipo"], "zona": [gap["de"], gap["ate"]]})
        if gap["tipo"] == "compra":
            pontos_compra += 0.5
        else:
            pontos_venda += 0.5

    if posicao <= 0.38:
        sinais.append({"tipo": "desconto", "rotulo": ROTULOS["desconto"], "forca": 0.35, "direcao": "compra"})
        pontos_compra += 0.35
    elif posicao >= 0.62:
        sinais.append({"tipo": "premio", "rotulo": ROTULOS["premio"], "forca": 0.35, "direcao": "venda"})
        pontos_venda += 0.35

    retracao = 1 - posicao
    if i_cfg["ote_inicio"] <= retracao <= i_cfg["ote_fim"]:
        sinais.append({"tipo": "ote", "rotulo": ROTULOS["ote"], "forca": 0.4, "direcao": "compra"})
        pontos_compra += 0.4

    direcao = None
    bruto = 0.0
    if pontos_compra > pontos_venda and pontos_compra > 0:
        direcao, bruto = "compra", pontos_compra
    elif pontos_venda > pontos_compra and pontos_venda > 0:
        direcao, bruto = "venda", pontos_venda

    pontuacao = min(1.0, bruto / 2.2) if direcao else 0.0
    rotulos = [s["rotulo"] for s in sinais if direcao is None or s["direcao"] == direcao]
    resumo = f"estrutura {estrutura['tendencia']}, {dealing_range['zona']}"
    if rotulos:
        resumo += "; " + ", ".join(rotulos[:4])

    return {
        "pontuacao": round(pontuacao, 3),
        "direcao": direcao,
        "sinais": sinais,
        "estrutura": estrutura["tendencia"],
        "dealing_range": dealing_range,
        "fvgs": fvgs[-4:],
        "order_blocks": blocos[-4:],
        "resumo": resumo,
    }
