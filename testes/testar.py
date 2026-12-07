"""Testes com dados sinteticos: validam os detectores sem depender de rede."""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scanner import compressao as mod_compressao  # noqa: E402
from scanner import confluencia as mod_confluencia  # noqa: E402
from scanner import ict as mod_ict  # noqa: E402
from scanner import perfil as mod_perfil  # noqa: E402
from scanner import vsa as mod_vsa  # noqa: E402
from scanner import wyckoff as mod_wyckoff  # noqa: E402
from scanner.config import carregar  # noqa: E402
from scanner.diario import Diario  # noqa: E402
from testes import sinteticos  # noqa: E402

resultados = []


def verificar(nome, condicao, detalhe=""):
    resultados.append((nome, bool(condicao), detalhe))
    marca = "OK  " if condicao else "FALHA"
    print(f"[{marca}] {nome}" + (f" -> {detalhe}" if detalhe else ""))


def leituras_completas(candles, cfg):
    leituras = {
        "wyckoff": mod_wyckoff.analisar(candles, cfg),
        "ict": mod_ict.analisar(candles, cfg),
        "vsa": mod_vsa.analisar(candles, cfg),
        "perfil_volume": mod_perfil.analisar(candles, cfg),
        "compressao": mod_compressao.analisar(candles, cfg),
    }
    return leituras


def rodar():
    cfg = carregar()

    # ------------------------------------------------------------ acumulacao
    candles = sinteticos.cenario_acumulacao()
    w = mod_wyckoff.analisar(candles, cfg)
    tipos = {e["tipo"] for e in w["eventos"]}
    verificar("acumulacao: faixa identificada", w["faixa"] is not None,
              f"janela={w['faixa']['janela'] if w['faixa'] else None}")
    verificar("acumulacao: volume secando detectado",
              bool(w["faixa"] and w["faixa"]["volume_secando"]),
              f"razao={w['faixa']['razao_volume']:.2f}" if w["faixa"] else "")
    verificar("acumulacao: spring detectado", "spring" in tipos, ", ".join(sorted(tipos)))
    verificar("acumulacao: teste apos spring detectado", "teste_apos_spring" in tipos)
    verificar("acumulacao: fase C", w["fase"] == "C", str(w["fase"]))
    verificar("acumulacao: direcao de compra", w["direcao"] == "compra", str(w["direcao"]))
    verificar("acumulacao: vies de acumulacao", w["bias"] == "acumulacao", w["bias"])
    niveis = w["niveis"] or {}
    verificar("acumulacao: stop abaixo do fundo da faixa",
              bool(niveis) and niveis["stop"] < w["faixa"]["fundo"],
              f"stop={niveis.get('stop'):.4f} fundo={w['faixa']['fundo']:.4f}" if niveis else "")
    verificar("acumulacao: alvo no topo da faixa",
              bool(niveis) and abs(niveis["alvo1"] - w["faixa"]["topo"]) < 1e-9)

    leituras = leituras_completas(candles, cfg)
    leituras["contexto"] = {"pontuacao": 0.5, "direcao": "compra", "resumo": "teste"}
    conf = mod_confluencia.avaliar(candles, leituras, cfg)
    verificar("acumulacao: confluencia aponta compra", conf["direcao"] == "compra",
              f"score={conf['score']}")
    verificar("acumulacao: veredito favoravel", conf["veredito"] in ("comprar", "preparar"),
              conf["veredito_texto"])
    verificar("acumulacao: niveis com risco/retorno calculado",
              conf["niveis"] and conf["niveis"].get("risco_retorno") is not None,
              f"R:R={conf['niveis'].get('risco_retorno') if conf['niveis'] else None}")

    # ----------------------------------------------------------- distribuicao
    candles = sinteticos.cenario_distribuicao()
    w = mod_wyckoff.analisar(candles, cfg)
    tipos = {e["tipo"] for e in w["eventos"]}
    verificar("distribuicao: faixa identificada", w["faixa"] is not None)
    verificar("distribuicao: upthrust detectado", "upthrust" in tipos, ", ".join(sorted(tipos)))
    verificar("distribuicao: direcao de venda", w["direcao"] == "venda", str(w["direcao"]))
    leituras = leituras_completas(candles, cfg)
    conf = mod_confluencia.avaliar(candles, leituras, cfg)
    verificar("distribuicao: veredito nao e de compra", conf["veredito"] != "comprar",
              conf["veredito_texto"])

    # -------------------------------------------------------- tendencia forte
    candles = sinteticos.cenario_tendencia_forte()
    w = mod_wyckoff.analisar(candles, cfg)
    verificar("tendencia forte: nao identifica faixa", w["faixa"] is None,
              "faixa encontrada" if w["faixa"] else "sem faixa")
    leituras = leituras_completas(candles, cfg)
    conf = mod_confluencia.avaliar(candles, leituras, cfg)
    verificar("tendencia forte: sem veredito de compra por Wyckoff",
              conf["veredito"] != "comprar" or not conf["niveis"],
              conf["veredito_texto"])

    # ------------------------------------------------------------------- ICT
    candles = sinteticos.cenario_fvg_alta()
    i = mod_ict.analisar(candles, cfg)
    tem_fvg_compra = any(g["tipo"] == "compra" for g in i["fvgs"])
    verificar("ICT: fair value gap de alta detectado", tem_fvg_compra,
              f"{len(i['fvgs'])} gaps abertos")
    verificar("ICT: estrutura reconhecida", i["estrutura"] in ("alta", "baixa", "lateral"),
              i["estrutura"])
    verificar("ICT: dealing range calculado", i["dealing_range"] is not None,
              f"posicao={i['dealing_range']['posicao'] if i['dealing_range'] else None}")

    # ------------------------------------------------------------------- VSA
    candles_vsa = sinteticos.cenario_vsa()
    v = mod_vsa.analisar(candles_vsa, cfg)
    tipos_vsa = {s["tipo"] for s in v["sinais"]}
    verificar("VSA: barra sem oferta detectada", "sem_oferta" in tipos_vsa, ", ".join(sorted(tipos_vsa)))
    verificar("VSA: volume de parada detectado", "volume_de_parada" in tipos_vsa)
    verificar("VSA: leitura de compra", v["direcao"] == "compra", str(v["direcao"]))

    # -------------------------------------------------------- perfil e squeeze
    candles = sinteticos.cenario_acumulacao()
    p = mod_perfil.analisar(candles, cfg)
    verificar("perfil: POC entre VAL e VAH",
              p["poc"] is not None and p["val"] <= p["poc"] <= p["vah"],
              f"VAL={p['val']:.2f} POC={p['poc']:.2f} VAH={p['vah']:.2f}")

    candles = sinteticos.cenario_squeeze()
    c = mod_compressao.analisar(candles, cfg)
    verificar("compressao: squeeze detectado", c["squeeze"],
              f"percentil={c['percentil_largura']}")

    # ---------------------------------------------------------------- diario
    cfg_teste = carregar()
    cfg_teste["diario"]["banco"] = "dados/teste_diario.db"
    caminho = os.path.join(cfg_teste["_raiz"], "dados", "teste_diario.db")
    for sufixo in ("", "-wal", "-shm"):
        if os.path.exists(caminho + sufixo):
            os.remove(caminho + sufixo)
    diario = Diario(cfg_teste)
    id1 = diario.criar({"symbol": "btcusdt", "timeframe": "5m", "direcao": "compra",
                        "modelos": ["wyckoff", "ict"], "entrada": 100, "stop": 98,
                        "alvo": 106, "risco_usd": 50, "fase_wyckoff": "C"})
    op = diario.obter(id1)
    verificar("diario: quantidade calculada pelo risco",
              abs(op["quantidade"] - 25.0) < 1e-6, f"quantidade={op['quantidade']}")
    fechada = diario.fechar(id1, 104)
    verificar("diario: R calculado corretamente",
              abs(fechada["resultado_r"] - 2.0) < 1e-6, f"R={fechada['resultado_r']}")
    verificar("diario: resultado em USD coerente",
              abs(fechada["resultado_usd"] - 100.0) < 1e-6, f"USD={fechada['resultado_usd']}")

    id2 = diario.criar({"symbol": "ETHUSDT", "timeframe": "15m", "direcao": "venda",
                        "modelos": ["wyckoff"], "entrada": 50, "stop": 51, "risco_usd": 40})
    diario.fechar(id2, 51)  # perda de 1R
    est = diario.estatisticas()
    verificar("diario: estatistica geral com duas operacoes",
              est["geral"]["operacoes"] == 2, str(est["geral"]))
    verificar("diario: soma de R = 1.0", abs(est["geral"]["soma_r"] - 1.0) < 1e-6,
              f"soma_r={est['geral']['soma_r']}")
    verificar("diario: estatistica por modelo inclui wyckoff",
              "wyckoff" in est["por_modelo"] and est["por_modelo"]["wyckoff"]["operacoes"] == 2,
              ", ".join(est["por_modelo"].keys()))
    diario.con.close()
    for sufixo in ("", "-wal", "-shm"):
        if os.path.exists(caminho + sufixo):
            os.remove(caminho + sufixo)

    # ---------------------------------------------------------------- resumo
    total = len(resultados)
    falhas = [nome for nome, ok, _ in resultados if not ok]
    print(f"\n{total - len(falhas)}/{total} verificacoes OK")
    if falhas:
        print("falharam: " + "; ".join(falhas))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(rodar())
