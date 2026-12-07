"""Indicadores e utilitarios estatisticos (apenas biblioteca padrao)."""

import math


def fechamentos(candles):
    return [c["close"] for c in candles]


def sma(valores, periodo):
    if len(valores) < periodo or periodo <= 0:
        return None
    return sum(valores[-periodo:]) / periodo


def sma_serie(valores, periodo):
    saida = []
    soma = 0.0
    for i, v in enumerate(valores):
        soma += v
        if i >= periodo:
            soma -= valores[i - periodo]
        saida.append(soma / periodo if i >= periodo - 1 else None)
    return saida


def ema_serie(valores, periodo):
    if not valores:
        return []
    k = 2.0 / (periodo + 1.0)
    saida = [valores[0]]
    for v in valores[1:]:
        saida.append(v * k + saida[-1] * (1 - k))
    return saida


def ema(valores, periodo):
    if len(valores) < periodo:
        return None
    return ema_serie(valores, periodo)[-1]


def true_range(candles):
    saida = []
    for i, c in enumerate(candles):
        if i == 0:
            saida.append(c["high"] - c["low"])
            continue
        anterior = candles[i - 1]["close"]
        saida.append(
            max(
                c["high"] - c["low"],
                abs(c["high"] - anterior),
                abs(c["low"] - anterior),
            )
        )
    return saida


def atr(candles, periodo=14):
    tr = true_range(candles)
    if len(tr) < periodo:
        return None
    serie = ema_serie(tr, periodo)
    return serie[-1] if serie else None


def atr_serie(candles, periodo=14):
    return ema_serie(true_range(candles), periodo)


def desvio_padrao(valores):
    n = len(valores)
    if n < 2:
        return 0.0
    media = sum(valores) / n
    return math.sqrt(sum((v - media) ** 2 for v in valores) / (n - 1))


def percentil(valores, valor):
    """Posicao percentual (0-100) de `valor` dentro de `valores`."""
    limpos = [v for v in valores if v is not None]
    if not limpos:
        return None
    menores = sum(1 for v in limpos if v <= valor)
    return 100.0 * menores / len(limpos)


def quantil(valores, q):
    limpos = sorted(v for v in valores if v is not None)
    if not limpos:
        return None
    if len(limpos) == 1:
        return limpos[0]
    pos = q * (len(limpos) - 1)
    baixo = int(math.floor(pos))
    alto = min(baixo + 1, len(limpos) - 1)
    peso = pos - baixo
    return limpos[baixo] * (1 - peso) + limpos[alto] * peso


def inclinacao(valores):
    """Coeficiente angular normalizado de uma regressao linear simples."""
    n = len(valores)
    if n < 3:
        return 0.0
    media_x = (n - 1) / 2.0
    media_y = sum(valores) / n
    num = sum((i - media_x) * (v - media_y) for i, v in enumerate(valores))
    den = sum((i - media_x) ** 2 for i in range(n))
    if den == 0:
        return 0.0
    coef = num / den
    return coef / media_y if media_y else 0.0


def bollinger(valores, periodo=20, desvios=2.0):
    if len(valores) < periodo:
        return None
    janela = valores[-periodo:]
    media = sum(janela) / periodo
    dp = desvio_padrao(janela)
    return {
        "media": media,
        "superior": media + desvios * dp,
        "inferior": media - desvios * dp,
        "largura": (2 * desvios * dp / media) if media else 0.0,
    }


def largura_bollinger_serie(valores, periodo=20, desvios=2.0):
    saida = []
    for i in range(len(valores)):
        if i < periodo - 1:
            saida.append(None)
            continue
        janela = valores[i - periodo + 1 : i + 1]
        media = sum(janela) / periodo
        dp = desvio_padrao(janela)
        saida.append((2 * desvios * dp / media) if media else 0.0)
    return saida


def keltner(candles, periodo=20, multiplicador=1.5):
    if len(candles) < periodo:
        return None
    base = ema(fechamentos(candles), periodo)
    faixa = atr(candles, periodo)
    if base is None or faixa is None:
        return None
    return {
        "media": base,
        "superior": base + multiplicador * faixa,
        "inferior": base - multiplicador * faixa,
    }


def vwap(candles):
    soma_pv = 0.0
    soma_v = 0.0
    for c in candles:
        tipico = (c["high"] + c["low"] + c["close"]) / 3.0
        soma_pv += tipico * c["volume"]
        soma_v += c["volume"]
    return soma_pv / soma_v if soma_v else None


def pivos(candles, fractal=2):
    """Topos e fundos por fractal: um topo exige `fractal` candles menores de cada lado."""
    topos, fundos = [], []
    n = len(candles)
    for i in range(fractal, n - fractal):
        alto = candles[i]["high"]
        baixo = candles[i]["low"]
        if all(candles[j]["high"] <= alto for j in range(i - fractal, i)) and all(
            candles[j]["high"] < alto for j in range(i + 1, i + fractal + 1)
        ):
            topos.append({"i": i, "preco": alto, "tempo": candles[i]["open_time"]})
        if all(candles[j]["low"] >= baixo for j in range(i - fractal, i)) and all(
            candles[j]["low"] > baixo for j in range(i + 1, i + fractal + 1)
        ):
            fundos.append({"i": i, "preco": baixo, "tempo": candles[i]["open_time"]})
    return topos, fundos


def corpo(candle):
    return abs(candle["close"] - candle["open"])


def spread(candle):
    return candle["high"] - candle["low"]


def fechamento_relativo(candle):
    """0 = fechou na minima do candle, 1 = fechou na maxima."""
    faixa = spread(candle)
    if faixa <= 0:
        return 0.5
    return (candle["close"] - candle["low"]) / faixa


def media_volume(candles, periodo=20, ate=None):
    fim = len(candles) if ate is None else ate
    ini = max(0, fim - periodo)
    janela = candles[ini:fim]
    if not janela:
        return 0.0
    return sum(c["volume"] for c in janela) / len(janela)
