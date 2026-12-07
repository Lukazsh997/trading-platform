"""Carregamento de configuracao com valores padrao e mesclagem recursiva."""

import json
import os

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAMINHO_PADRAO = os.path.join(RAIZ, "config.json")

PADRAO = {
    "mercado": {
        "corretora": "binance",
        "mercado": "spot",
        "moeda_cotacao": "USDT",
        "timeframes": ["5m", "15m"],
        "candles_por_timeframe": 400,
    },
    "universo": {
        "modo": "top_volume",
        "quantidade": 80,
        "volume_minimo_usd_24h": 3_000_000,
        "incluir_sempre": ["BTCUSDT", "ETHUSDT"],
        "excluir": [],
        "excluir_alavancados": True,
        "lista_fixa": [],
    },
    "varredura": {
        "intervalo_segundos": 120,
        "pausa_entre_requisicoes": 0.12,
        "candles_recentes_para_eventos": 12,
    },
    "wyckoff": {
        "ativo": True,
        "peso": 3.0,
        "janelas": [24, 36, 48, 60, 80],
        "largura_maxima_atr": 9.0,
        "largura_minima_atr": 1.8,
        "largura_maxima_percentual": 0.10,
        "contencao_minima": 0.85,
        "toques_minimos_por_lado": 2,
        "fator_secagem_volume": 0.85,
        "penetracao_minima_spring": 0.04,
        "volume_teste_maximo": 0.75,
        "volume_sos_minimo": 1.4,
    },
    "ict": {
        "ativo": True,
        "peso": 1.5,
        "fractal": 2,
        "deslocamento_minimo_atr": 1.1,
        "tolerancia_liquidez_atr": 0.15,
        "ote_inicio": 0.62,
        "ote_fim": 0.79,
        "usar_killzones": False,
    },
    "vsa": {
        "ativo": True,
        "peso": 1.0,
        "periodo_media": 20,
        "spread_estreito": 0.7,
        "volume_baixo": 0.7,
        "volume_climax": 2.0,
    },
    "perfil_volume": {"ativo": True, "peso": 1.0, "candles": 120, "faixas": 48, "area_valor": 0.7},
    "compressao": {
        "ativo": True,
        "peso": 0.8,
        "periodo_bollinger": 20,
        "desvios": 2.0,
        "periodo_keltner": 20,
        "multiplicador_keltner": 1.5,
        "percentil_squeeze": 20,
    },
    "contexto": {"ativo": True, "peso": 1.0, "timeframe": "1h", "ema_rapida": 50, "ema_lenta": 200},
    "alertas": {
        "score_minimo": 45,
        "score_forte": 60,
        "cooldown_minutos": 90,
        "eventos_que_ligam": ["spring", "teste_apos_spring", "upthrust", "sos", "sow"],
        "canais": {
            "console": {"ativo": True},
            "arquivo": {"ativo": True, "caminho": "dados/alertas.log"},
            "telegram": {"ativo": False, "token": "", "chat_id": ""},
            "webhook": {"ativo": False, "url": "", "cabecalhos": {}},
            "callmebot_whatsapp": {"ativo": False, "telefone": "", "apikey": ""},
            "ligacao_twilio": {
                "ativo": False,
                "account_sid": "",
                "auth_token": "",
                "de": "",
                "para": "",
                "somente_score_forte": True,
            },
        },
    },
    "servidor": {"host": "127.0.0.1", "porta": 8777, "abrir_navegador": True},
    "diario": {
        "banco": "dados/diario.db",
        "risco_padrao_usd": 50,
        "modelos": ["wyckoff", "ict", "vsa", "perfil_volume", "compressao", "discricionario"],
    },
}


def _mesclar(base, novo):
    saida = dict(base)
    for chave, valor in (novo or {}).items():
        if chave.startswith("_"):
            continue
        if isinstance(valor, dict) and isinstance(saida.get(chave), dict):
            saida[chave] = _mesclar(saida[chave], valor)
        else:
            saida[chave] = valor
    return saida


def carregar(caminho=None):
    caminho = caminho or CAMINHO_PADRAO
    dados = {}
    if os.path.exists(caminho):
        with open(caminho, "r", encoding="utf-8") as arq:
            dados = json.load(arq)
    cfg = _mesclar(PADRAO, dados)
    cfg["_raiz"] = RAIZ
    return cfg


def caminho_absoluto(cfg, relativo):
    if os.path.isabs(relativo):
        return relativo
    return os.path.join(cfg.get("_raiz", RAIZ), relativo)
