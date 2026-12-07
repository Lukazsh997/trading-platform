"""Diario de operacoes: registro, fechamento e estatisticas por modelo, par, fase e horario."""

import os
import sqlite3
import time
from datetime import datetime

from .config import caminho_absoluto

CAMPOS = (
    "id, criado_em, aberto_em, symbol, timeframe, direcao, modelos, fase_wyckoff, "
    "entrada, stop, alvo, quantidade, risco_usd, status, fechado_em, saida, "
    "resultado_usd, resultado_r, score_sinal, notas"
)


class Diario:
    def __init__(self, cfg):
        caminho = caminho_absoluto(cfg, cfg["diario"]["banco"])
        os.makedirs(os.path.dirname(caminho), exist_ok=True)
        self.cfg = cfg
        self.con = sqlite3.connect(caminho, check_same_thread=False)
        self.con.execute("PRAGMA journal_mode=WAL")
        self.con.execute(
            """CREATE TABLE IF NOT EXISTS operacoes (
                   id INTEGER PRIMARY KEY AUTOINCREMENT,
                   criado_em INTEGER, aberto_em INTEGER,
                   symbol TEXT, timeframe TEXT, direcao TEXT,
                   modelos TEXT, fase_wyckoff TEXT,
                   entrada REAL, stop REAL, alvo REAL,
                   quantidade REAL, risco_usd REAL,
                   status TEXT DEFAULT 'aberta',
                   fechado_em INTEGER, saida REAL,
                   resultado_usd REAL, resultado_r REAL,
                   score_sinal REAL, notas TEXT)"""
        )
        self.con.commit()

    # ------------------------------------------------------------------ escrita
    def criar(self, dados):
        agora = int(time.time())
        entrada = float(dados["entrada"])
        stop = float(dados["stop"])
        if entrada == stop:
            raise ValueError("entrada e stop nao podem ser iguais")
        modelos = dados.get("modelos") or []
        if isinstance(modelos, str):
            modelos = [m.strip() for m in modelos.split(",") if m.strip()]
        risco_usd = dados.get("risco_usd")
        quantidade = dados.get("quantidade")
        if quantidade in (None, "", 0) and risco_usd:
            quantidade = float(risco_usd) / abs(entrada - stop)
        cur = self.con.execute(
            """INSERT INTO operacoes
               (criado_em, aberto_em, symbol, timeframe, direcao, modelos, fase_wyckoff,
                entrada, stop, alvo, quantidade, risco_usd, status, score_sinal, notas)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,'aberta',?,?)""",
            (
                agora,
                int(dados.get("aberto_em") or agora),
                (dados.get("symbol") or "").upper(),
                dados.get("timeframe") or "",
                dados.get("direcao") or "compra",
                ",".join(modelos),
                dados.get("fase_wyckoff") or "",
                entrada,
                stop,
                float(dados["alvo"]) if dados.get("alvo") not in (None, "") else None,
                float(quantidade) if quantidade not in (None, "") else None,
                float(risco_usd) if risco_usd not in (None, "") else None,
                float(dados["score_sinal"]) if dados.get("score_sinal") not in (None, "") else None,
                dados.get("notas") or "",
            ),
        )
        self.con.commit()
        return cur.lastrowid

    def fechar(self, id_operacao, saida, fechado_em=None, notas=None):
        linha = self.obter(id_operacao)
        if not linha:
            raise ValueError("operacao nao encontrada")
        saida = float(saida)
        entrada, stop = linha["entrada"], linha["stop"]
        risco_unitario = abs(entrada - stop)
        if linha["direcao"] == "venda":
            variacao = entrada - saida
        else:
            variacao = saida - entrada
        resultado_r = variacao / risco_unitario if risco_unitario else 0.0
        if linha.get("quantidade"):
            resultado_usd = variacao * linha["quantidade"]
        elif linha.get("risco_usd"):
            resultado_usd = resultado_r * linha["risco_usd"]
        else:
            resultado_usd = None
        self.con.execute(
            """UPDATE operacoes SET status='fechada', saida=?, fechado_em=?,
                   resultado_r=?, resultado_usd=?, notas=COALESCE(?, notas)
               WHERE id=?""",
            (
                saida,
                int(fechado_em or time.time()),
                resultado_r,
                resultado_usd,
                notas,
                id_operacao,
            ),
        )
        self.con.commit()
        return self.obter(id_operacao)

    def atualizar(self, id_operacao, dados):
        permitidos = {"stop", "alvo", "notas", "modelos", "status", "quantidade", "risco_usd"}
        partes, valores = [], []
        for chave, valor in dados.items():
            if chave not in permitidos:
                continue
            if chave == "modelos" and isinstance(valor, list):
                valor = ",".join(valor)
            partes.append(f"{chave}=?")
            valores.append(valor)
        if not partes:
            return self.obter(id_operacao)
        valores.append(id_operacao)
        self.con.execute(f"UPDATE operacoes SET {', '.join(partes)} WHERE id=?", valores)
        self.con.commit()
        return self.obter(id_operacao)

    def remover(self, id_operacao):
        self.con.execute("DELETE FROM operacoes WHERE id=?", (id_operacao,))
        self.con.commit()

    # ------------------------------------------------------------------ leitura
    def _linha(self, l):
        chaves = [c.strip() for c in CAMPOS.split(",")]
        item = dict(zip(chaves, l))
        item["modelos"] = [m for m in (item.get("modelos") or "").split(",") if m]
        return item

    def obter(self, id_operacao):
        cur = self.con.execute(f"SELECT {CAMPOS} FROM operacoes WHERE id=?", (id_operacao,))
        linha = cur.fetchone()
        return self._linha(linha) if linha else None

    def listar(self, status=None, limite=500):
        if status:
            cur = self.con.execute(
                f"SELECT {CAMPOS} FROM operacoes WHERE status=? ORDER BY aberto_em DESC LIMIT ?",
                (status, limite),
            )
        else:
            cur = self.con.execute(
                f"SELECT {CAMPOS} FROM operacoes ORDER BY aberto_em DESC LIMIT ?", (limite,)
            )
        return [self._linha(l) for l in cur.fetchall()]

    # -------------------------------------------------------------- estatistica
    def estatisticas(self):
        operacoes = self.listar(limite=5000)
        fechadas = [o for o in operacoes if o["status"] == "fechada" and o["resultado_r"] is not None]
        abertas = [o for o in operacoes if o["status"] == "aberta"]

        def agregar(itens):
            if not itens:
                return None
            rs = [o["resultado_r"] for o in itens]
            ganhos = [r for r in rs if r > 0]
            perdas = [r for r in rs if r <= 0]
            soma_ganhos = sum(ganhos)
            soma_perdas = abs(sum(perdas))
            return {
                "operacoes": len(itens),
                "acertos": len(ganhos),
                "erros": len(perdas),
                "taxa_acerto": round(100.0 * len(ganhos) / len(itens), 1),
                "soma_r": round(sum(rs), 2),
                "media_r": round(sum(rs) / len(rs), 3),
                "fator_lucro": round(soma_ganhos / soma_perdas, 2) if soma_perdas else None,
                "melhor_r": round(max(rs), 2),
                "pior_r": round(min(rs), 2),
                "resultado_usd": round(
                    sum(o["resultado_usd"] or 0 for o in itens), 2
                ),
            }

        por_modelo = {}
        for op in fechadas:
            for modelo in op["modelos"] or ["sem_modelo"]:
                por_modelo.setdefault(modelo, []).append(op)
        por_par = {}
        for op in fechadas:
            por_par.setdefault(op["symbol"], []).append(op)
        por_fase = {}
        for op in fechadas:
            por_fase.setdefault(op["fase_wyckoff"] or "sem_fase", []).append(op)
        por_hora = {}
        for op in fechadas:
            hora = datetime.fromtimestamp(op["aberto_em"]).strftime("%H")
            por_hora.setdefault(hora, []).append(op)

        curva, acumulado = [], 0.0
        for op in sorted(fechadas, key=lambda o: o["fechado_em"] or 0):
            acumulado += op["resultado_r"]
            curva.append({"tempo": op["fechado_em"], "r_acumulado": round(acumulado, 3)})

        pico, drawdown = 0.0, 0.0
        for ponto in curva:
            pico = max(pico, ponto["r_acumulado"])
            drawdown = min(drawdown, ponto["r_acumulado"] - pico)

        return {
            "geral": agregar(fechadas) or {"operacoes": 0},
            "abertas": len(abertas),
            "drawdown_maximo_r": round(drawdown, 2),
            "por_modelo": {k: agregar(v) for k, v in sorted(por_modelo.items())},
            "por_par": {
                k: agregar(v)
                for k, v in sorted(por_par.items(), key=lambda kv: -len(kv[1]))[:15]
            },
            "por_fase": {k: agregar(v) for k, v in sorted(por_fase.items())},
            "por_hora": {k: agregar(v) for k, v in sorted(por_hora.items())},
            "curva_r": curva,
        }
