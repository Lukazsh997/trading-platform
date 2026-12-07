# Scanner de confluências em cripto — Wyckoff + SMC/ICT + VSA + perfil de volume

Varre dezenas de pares da Binance nos gráficos de 5 e 15 minutos, identifica lateralizações
(faixas de negociação de Wyckoff), cruza os sinais de vários modelos e responde a uma única
pergunta por ativo: **vale a pena comprar ali ou não**.

Roda local, em Python puro (sem bibliotecas externas), com painel no navegador e alerta no
celular. Usa a API pública da Binance — sem conta, sem chave, sem custo.

---

## 1. Instalação

Precisa só de **Python 3.9 ou mais novo**.

```bash
cd scanner-wyckoff
python executar.py conexao      # testa o acesso aos dados da Binance
python executar.py painel       # inicia a varredura e abre o painel
```

No Windows, dê dois cliques em `iniciar.bat`.
O painel abre em <http://127.0.0.1:8777>.

Para ver a interface sem esperar a primeira varredura (dados sintéticos):

```bash
python executar.py demo
```

## 2. Comandos

| comando | o que faz |
|---|---|
| `python executar.py painel` | varredura contínua + painel no navegador |
| `python executar.py varrer` | uma varredura, resultado no terminal |
| `python executar.py analisar SOLUSDT 15m` | análise detalhada de um par |
| `python executar.py conexao` | testa Binance e mostra o universo de pares |
| `python executar.py testar-alertas` | dispara mensagem de teste nos canais ativos |
| `python executar.py testes` | roda os testes com dados sintéticos |
| `python executar.py demo` | painel com cenários sintéticos, sem rede |

## 3. Os modelos usados

O veredito é a soma ponderada de seis leituras independentes. Cada uma devolve uma direção
(compra/venda) e uma força de 0 a 100%; o peso de cada uma está no `config.json`.

### Wyckoff — peso 3,0 (o modelo principal)
- **Faixa de negociação**: janelas de 24 a 80 candles, largura entre 1,8 e 9 ATR, contenção
  mínima de 85% dos fechamentos, ao menos 2 toques em cada borda.
- **Volume secando**: compara o volume médio do último terço da faixa com o do primeiro.
- **Fases A a E**: parada da tendência, construção da causa, teste final, saída da faixa,
  tendência fora da faixa.
- **Eventos**: spring (varrida do fundo com retorno), teste do spring com volume baixo,
  upthrust/UTAD, SOS e SOW (rompimentos com volume), LPS e LPSY.
- **Plano**: stop abaixo da mínima do spring, alvo 1 na borda oposta da faixa, alvo 2 na
  projeção da causa (altura da faixa somada ao rompimento).

### Smart Money Concepts / ICT — peso 1,5
- Estrutura de mercado: BOS (rompimento) e MSS/CHoCH (mudança de caráter).
- **Order blocks** não mitigados — o último candle contrário antes do deslocamento.
- **Fair value gaps** (imbalances) ainda abertos, e quando o preço volta a testá-los.
- **Varrida de liquidez** em topos/fundos iguais (stop hunt) com fechamento de volta.
- **Dealing range**: prêmio x desconto e a zona OTE (retração de 0,62 a 0,79).

### VSA — Volume Spread Analysis — peso 1,0
Leitura barra a barra de esforço x resultado: barra sem oferta, barra sem demanda, volume de
parada (absorção), clímax de compra, barra de força, barra de fraqueza, upthrust bar e
esforço sem resultado.

### Perfil de volume — peso 1,0
POC, área de valor (70%), VAH/VAL, nós de baixo volume (LVN) como alvos, e VWAP. Diz se o
mercado está equilibrado dentro do valor ou se houve aceitação fora dele.

### Compressão de volatilidade — peso 0,8
Squeeze de Bollinger dentro do Keltner, percentil da largura de banda nos últimos 100
candles, NR7 e contração de ATR. Mede energia acumulada para o rompimento.

### Contexto do tempo gráfico maior — peso 1,0
EMA 50 x EMA 200 no gráfico de 1 hora, para não comprar contra a maré.

### Outros modelos que dão para acrescentar depois
Order flow / footprint e delta de agressão (exige dados tick a tick, que a API pública da
Binance não entrega em histórico), Market Profile com TPO por sessão, funding rate e open
interest do mercado futuro da Binance (endpoints públicos, bons como filtro de sentimento),
divergências de RSI/OBV, e padrões de Al Brooks (price action barra a barra).
A arquitetura é modular: cada modelo é um arquivo em `scanner/` com uma função `analisar`
que devolve `{"direcao", "pontuacao", "resumo"}`.

## 4. Como ler o veredito

| veredito | significado |
|---|---|
| **VALE A PENA COMPRAR** | score acima do forte (60), Wyckoff do lado comprador, pelo menos 2 modelos a favor e risco/retorno aceitável |
| **QUASE — ESPERAR O GATILHO** | o cenário está montado, mas falta o evento que confirma; o campo *gatilho* diz exatamente o que esperar |
| **NÃO COMPRAR — PRESSÃO VENDEDORA** | a confluência aponta para o lado vendedor (upthrust, SOW, distribuição) |
| **NÃO VALE A PENA AGORA** | sem confluência suficiente |

O cartão sempre mostra o que pesou **a favor** e as **ressalvas** (inclusive quando o preço já
se afastou da zona ideal de entrada — comprar atrasado piora o risco).

## 5. Alertas no celular

Edite a seção `alertas.canais` do `config.json`.

**Telegram** (o mais simples e gratuito):
1. No Telegram, fale com o `@BotFather`, mande `/newbot` e copie o token.
2. Mande qualquer mensagem para o seu bot.
3. Abra `https://api.telegram.org/bot<SEU_TOKEN>/getUpdates` e copie o `chat.id`.
4. Preencha `token` e `chat_id`, com `"ativo": true`.

**Ligação telefônica** (Twilio, pago, poucos centavos por chamada):
preencha `ligacao_twilio` com `account_sid`, `auth_token`, o número `de` (comprado na Twilio)
e o seu número em `para`. Com `somente_score_forte: true`, só liga nos sinais acima de 60.

**WhatsApp** (CallMeBot, gratuito): siga o cadastro em callmebot.com, preencha `telefone`
(com código do país) e `apikey`.

**Webhook**: qualquer URL que receba JSON — útil para Discord, Slack, n8n ou automações suas.

O painel também emite som e notificação do navegador quando chega um alerta novo (marque
*avisos do navegador* no topo).

Controle de ruído: `cooldown_minutos` (padrão 90) impede repetir o mesmo sinal, e
`eventos_que_ligam` exige um evento de Wyckoff para alertas que não sejam de compra.

## 6. Diário de operações

Aba **Diário**: registre par, direção, entrada, stop, alvo, risco em dólar e quais modelos
embasaram a entrada. O botão *registrar operação* no cartão do radar já preenche tudo a partir
do sinal. A quantidade é calculada sozinha a partir do risco.

Ao fechar, o sistema calcula o resultado em **R** (múltiplos do risco) e em dólar.

Aba **Estatísticas**: taxa de acerto, soma e média de R, fator de lucro, drawdown máximo e
curva de R acumulado — tudo quebrado **por modelo, por par, por fase de Wyckoff e por horário
de entrada**. É isso que mostra, depois de algumas dezenas de operações, qual modelo realmente
funciona para você e qual só gera ruído.

## 7. Ajustes principais no `config.json`

| chave | efeito |
|---|---|
| `universo.quantidade` | quantos pares acompanhar (padrão 80, por volume de 24h) |
| `universo.lista_fixa` | lista própria de pares; ignora o ranking de volume |
| `mercado.timeframes` | `["5m","15m"]` — pode incluir `"1m"`, `"30m"`, `"1h"` |
| `varredura.intervalo_segundos` | 120 é confortável; abaixo de 60 aumenta o risco de limite da API |
| `alertas.score_minimo` / `score_forte` | sensibilidade dos alertas |
| `wyckoff.largura_maxima_atr` | faixas mais largas passam a ser aceitas |
| `wyckoff.penetracao_minima_spring` | quanto o preço precisa furar o fundo para contar como spring |
| pesos de cada modelo | mudam o peso relativo na confluência |

## 8. Arquivos

```
executar.py            comandos de linha
config.json            toda a configuração
scanner/
  candles.py           Binance + cache SQLite
  indicadores.py       EMA, ATR, Bollinger, Keltner, VWAP, pivôs, quantis
  wyckoff.py           faixa, fases e eventos
  ict.py               estrutura, order blocks, FVG, liquidez, OTE
  vsa.py               volume x amplitude
  perfil.py            perfil de volume, POC, área de valor
  compressao.py        squeeze e contração de volatilidade
  confluencia.py       score, veredito e plano de trade
  alertas.py           Telegram, webhook, WhatsApp, ligação
  diario.py            operações e estatísticas
  motor.py             laço de varredura
  servidor.py          servidor HTTP local e API
web/painel.html        painel (radar, gráfico, diário, estatísticas, alertas)
testes/                cenários sintéticos e verificações
dados/                 cache de candles, diário e log de alertas (criado ao rodar)
```

## 9. Se o radar ficar vazio

**A primeira varredura demora.** Ela baixa o histórico completo (400 candles) de cada par em
cada timeframe — de 1 a 3 minutos para 80 pares. Os cartões vão aparecendo conforme ficam
prontos, e o topo do painel mostra *varrendo X de Y*. A partir do segundo ciclo só as
atualizações são baixadas e cada ciclo leva poucos segundos.

**Se aparecer a faixa vermelha "sem acesso aos dados de mercado"**, rode no terminal:

```bash
python executar.py conexao
```

Ele testa endereço por endereço e diz o que falhou. As causas mais comuns:

| sintoma no diagnóstico | o que fazer |
|---|---|
| tudo com `URLError` ou timeout | internet caiu, firewall do Windows ou antivírus bloqueando o `python.exe`; teste em outra rede (4G do celular) |
| `CERTIFICATE_VERIFY_FAILED` | `pip install --upgrade certifi` e desligar a inspeção de HTTPS do antivírus para o Python |
| `HTTP 451` | bloqueio regional da Binance — o scanner troca sozinho para a Bybit |
| proxy aparece no diagnóstico | rede corporativa; configure `HTTPS_PROXY` ou use outra rede |

**Fonte de dados alternativa**: se nenhum endereço da Binance responder, o scanner passa a usar
a API pública da Bybit automaticamente, sem configuração. O topo do painel mostra qual fonte
está em uso.

## 10. Limites honestos

- O sistema **não** prevê o futuro: ele mede confluência de contexto. Spring de livro falha
  como qualquer outro setup.
- Candles de 5 minutos em altcoins de baixa liquidez produzem muitos falsos positivos. O filtro
  `volume_minimo_usd_24h` existe para isso.
- Só usa dados de candle fechado (OHLCV). Fluxo de ordens e livro não entram nessa versão.
- O perfil de volume é aproximado a partir dos candles, não do livro de negócios.
- Não envia ordens para corretora nenhuma. A execução é sua.
