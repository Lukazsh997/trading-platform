#!/usr/bin/env python3
"""Scanner de confluencias em criptomoedas (Wyckoff + SMC/ICT + VSA + perfil de volume).

Uso:
    python executar.py painel              inicia a varredura e abre o painel no navegador
    python executar.py varrer              faz uma varredura e imprime o resultado no terminal
    python executar.py analisar BTCUSDT 5m analise detalhada de um par
    python executar.py conexao             testa o acesso aos dados publicos da Binance
    python executar.py testar-alertas      envia uma mensagem de teste pelos canais ativos
    python executar.py testes              roda os testes com dados sinteticos
"""

import json
import sys
import threading
import time
import webbrowser

from scanner import candles as mod_candles
from scanner.alertas import Notificador, montar_mensagem
from scanner.config import carregar
from scanner.diario import Diario
from scanner.motor import Motor, resumir
from scanner.servidor import criar_servidor
from scanner.wyckoff import NOMES_EVENTOS

CORES = {
    "comprar": "\033[92m",
    "preparar": "\033[93m",
    "evitar": "\033[91m",
    "neutro": "\033[90m",
    "fim": "\033[0m",
}


def _colorir(texto, veredito):
    return f"{CORES.get(veredito,'')}{texto}{CORES['fim']}"


def comando_painel(cfg):
    notificador = Notificador(cfg)
    diario = Diario(cfg)
    motor = Motor(cfg, notificador)
    servidor = criar_servidor(cfg, motor, diario, notificador)
    endereco = f"http://{cfg['servidor']['host']}:{cfg['servidor']['porta']}"

    ok, detalhe = mod_candles.testar_conexao()
    if ok:
        print(f"\nfonte de dados: {detalhe}")
    else:
        print(
            f"\n*** SEM ACESSO AOS DADOS DE MERCADO ***\n{detalhe}\n"
            "O painel abre assim mesmo e segue tentando. Rode 'python executar.py conexao' "
            "em outra janela para ver o diagnostico detalhado.\n"
        )

    parar = threading.Event()
    threading.Thread(target=motor.loop, args=(parar,), daemon=True).start()
    threading.Thread(target=servidor.serve_forever, daemon=True).start()

    print(f"\nPainel em {endereco}")
    print("A primeira varredura baixa o historico de todos os pares e leva de 1 a 3 minutos; "
          "os cartoes vao aparecendo no painel conforme ficam prontos.")
    print(f"Timeframes: {', '.join(cfg['mercado']['timeframes'])} | "
          f"varredura a cada {cfg['varredura']['intervalo_segundos']}s")
    print("Pressione Ctrl+C para encerrar.\n")
    if cfg["servidor"].get("abrir_navegador"):
        threading.Timer(1.5, lambda: webbrowser.open(endereco)).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nencerrando...")
        parar.set()
        servidor.shutdown()


def comando_demo(cfg, abrir=True):
    """Abre o painel com cenarios sinteticos (sem rede), para conferir a interface."""
    from testes import sinteticos

    notificador = Notificador(cfg)
    diario = Diario(cfg)
    motor = Motor(cfg, None)
    cenarios = [
        ("ACUMULA-DEMO", "5m", sinteticos.cenario_acumulacao()),
        ("DISTRIB-DEMO", "5m", sinteticos.cenario_distribuicao()),
        ("TENDENCIA-DEMO", "15m", sinteticos.cenario_tendencia_forte()),
        ("FVG-DEMO", "5m", sinteticos.cenario_fvg_alta()),
        ("VSA-DEMO", "5m", sinteticos.cenario_vsa()),
        ("SQUEEZE-DEMO", "15m", sinteticos.cenario_squeeze()),
    ]
    resultados = []
    for symbol, timeframe, candles in cenarios:
        res = motor.analisar_par(symbol, timeframe, candles=candles, candles_maior=[])
        if res:
            resultados.append(res)
    resultados.sort(
        key=lambda r: ({"comprar": 0, "preparar": 1, "evitar": 2, "neutro": 3}
                       .get(r["confluencia"]["veredito"], 9), -r["confluencia"]["score"])
    )
    motor.estado.update({
        "ciclo": 1,
        "varrendo": False,
        "atualizado_em": int(time.time()),
        "duracao_segundos": 0.0,
        "universo": [s for s, _, _ in cenarios],
        "resultados": resultados,
        "erros": ["modo demonstracao: dados sinteticos, sem acesso a Binance"],
    })
    servidor = criar_servidor(cfg, motor, diario, notificador)
    endereco = f"http://{cfg['servidor']['host']}:{cfg['servidor']['porta']}"
    threading.Thread(target=servidor.serve_forever, daemon=True).start()
    print(f"\nmodo demonstracao em {endereco} (dados sinteticos)\nCtrl+C para encerrar.\n")
    if abrir and cfg["servidor"].get("abrir_navegador"):
        threading.Timer(1.5, lambda: webbrowser.open(endereco)).start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        servidor.shutdown()


def comando_varrer(cfg):
    motor = Motor(cfg, Notificador(cfg))
    estado = motor.varrer_uma_vez()
    print("\n" + resumir(estado) + "\n")
    cabecalho = f"{'par':<14}{'tf':<5}{'veredito':<26}{'score':>6}  {'fase':<5}eventos"
    print(cabecalho)
    print("-" * len(cabecalho))
    for r in estado["resultados"][:40]:
        conf = r["confluencia"]
        wyck = r.get("wyckoff") or {}
        eventos = ", ".join(e["tipo"] for e in wyck.get("eventos", [])) or "-"
        linha = (
            f"{r['symbol']:<14}{r['timeframe']:<5}{conf['veredito_texto']:<26}"
            f"{conf['score']:>6.1f}  {(wyck.get('fase') or '-'):<5}{eventos}"
        )
        print(_colorir(linha, conf["veredito"]))
    if estado.get("erros"):
        print("\navisos:")
        for erro in estado["erros"][:10]:
            print(f"  - {erro}")


def comando_analisar(cfg, symbol, timeframe):
    motor = Motor(cfg, None)
    res = motor.analisar_par(symbol.upper(), timeframe)
    if not res:
        print("sem dados suficientes para esse par/timeframe")
        return
    print("\n" + montar_mensagem(res) + "\n")
    for chave in ("wyckoff", "ict", "vsa", "perfil_volume", "compressao", "contexto"):
        leitura = res.get(chave)
        if not leitura:
            continue
        print(f"[{chave}] direcao={leitura.get('direcao')} "
              f"pontuacao={leitura.get('pontuacao')} :: {leitura.get('resumo')}")
    conf = res["confluencia"]
    print(f"\nscore compra={conf['score_compra']} venda={conf['score_venda']} -> {conf['veredito_texto']}")


def comando_conexao(cfg):
    print("testando os enderecos publicos de mercado...\n")
    linhas, proxies = mod_candles.diagnosticar()
    for host, ok, detalhe in linhas:
        print(f"  [{'OK ' if ok else 'X  '}] {host:<38} {detalhe}")
    if proxies:
        print("\nproxy configurado no sistema: " + ", ".join(f"{k}={v}" for k, v in proxies.items()))

    ok, detalhe = mod_candles.testar_conexao()
    print("\n" + ("conexao OK: " if ok else "FALHA: ") + detalhe)
    if not ok:
        texto = " ".join(d for _, _, d in linhas).upper()
        print(
            "\nO que costuma resolver:\n"
            "  1. confira se a internet esta funcionando no navegador;\n"
            "  2. libere o python.exe no firewall do Windows e no antivirus;\n"
            "  3. se estiver em rede corporativa ou VPN, teste em outra rede (ex.: 4G do celular);\n"
            "  4. abra https://data-api.binance.vision/api/v3/ping no navegador: se tambem nao abrir,\n"
            "     o bloqueio e da rede, nao do programa."
        )
        if "CERTIFICATE" in texto or "SSL" in texto:
            print(
                "\nO erro e de certificado SSL. Normalmente resolve com:\n"
                "  pip install --upgrade certifi\n"
                "e, se o antivirus fizer inspecao de HTTPS (Kaspersky, Avast, ESET), desligar\n"
                "essa inspecao para o python.exe."
            )
        if "451" in texto:
            print(
                "\nHTTP 451 significa bloqueio regional da Binance. O scanner tenta a Bybit sozinho;\n"
                "se a Bybit tambem falhar, use uma VPN ou troque a fonte de dados."
            )
        return
    pares = mod_candles.listar_universo(cfg)
    print(f"universo: {len(pares)} pares. Primeiros 15: {', '.join(pares[:15])}")
    if pares:
        amostra = mod_candles.buscar_klines(pares[0], cfg["mercado"]["timeframes"][0], 5)
        print(f"amostra de candles de {pares[0]}: {len(amostra)} barras, "
              f"ultimo fechamento {amostra[-1]['close'] if amostra else '-'}")


def comando_testar_alertas(cfg):
    erros = Notificador(cfg).testar_canais()
    print("falhas: " + " | ".join(erros) if erros else "mensagem de teste enviada pelos canais ativos")


def comando_testes():
    from testes.testar import rodar

    rodar()


def principal(argumentos):
    cfg = carregar()
    comando = argumentos[0] if argumentos else "painel"
    if comando == "painel":
        comando_painel(cfg)
    elif comando == "demo":
        comando_demo(cfg, abrir="--sem-navegador" not in argumentos)
    elif comando == "varrer":
        comando_varrer(cfg)
    elif comando == "analisar":
        if len(argumentos) < 2:
            print("uso: python executar.py analisar BTCUSDT 5m")
            return 1
        comando_analisar(cfg, argumentos[1], argumentos[2] if len(argumentos) > 2 else "5m")
    elif comando in ("conexao", "testar-conexao"):
        comando_conexao(cfg)
    elif comando == "testar-alertas":
        comando_testar_alertas(cfg)
    elif comando == "testes":
        comando_testes()
    elif comando == "config":
        print(json.dumps({k: v for k, v in cfg.items() if not k.startswith("_")}, indent=2))
    else:
        print(__doc__)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
