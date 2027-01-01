---
title: Cruzamento de médias móveis com stop ATR
category: trading-strategies
---

## Explicação

A estratégia de **cruzamento de médias móveis** compra quando uma média curta
cruza acima de uma média longa (*golden cross*) e vende quando a média curta
cruza abaixo (*death cross*). É uma estratégia de acompanhamento de tendência,
aplicada apenas na direção comprada (*long*) neste curso.

A estratégia implementada no projeto é `SmaCrossStrategy` (nome de registro
`sma_cross`, título "Cruzamento de médias com stop ATR"), com parâmetros:

- `fast_period` (padrão 20): período da SMA rápida;
- `slow_period` (padrão 50): período da SMA lenta, com `fast_period <
  slow_period`;
- `atr_period` (padrão 14): período do Average True Range (ATR);
- `atr_stop_multiple` (padrão 2.0): múltiplo do ATR usado no stop.

`fast_period`, `slow_period` e `atr_period` devem ser inteiros positivos
(`>= 1`); `atr_stop_multiple` deve ser um número positivo (`>= 1`, por exemplo
2.0). Além disso, `fast_period` deve ser estritamente menor que `slow_period`.

### Regras de sinal

As decisões são tomadas com os dados disponíveis até a barra `t` (índice
`-1`), conforme `strategy.on_bar(ctx)`, e usam as duas últimas barras:

1. **Histórico insuficiente:** se `len(bars) <= slow_period + atr_period`,
   retorna `HOLD` com motivo `insufficient_history` — a SMA lenta e o ATR ainda
   não têm warm-up confiável.
2. **Cruzamento de alta (posição plana):** se `fast[-2] <= slow[-2]` e
   `fast[-1] > slow[-1]`, retorna `ENTER_LONG` com motivo `sma_cross_up` e
   `stop_loss = close − atr_stop_multiple × ATR[-1]` (arredondado para 8 casas
   decimais).
3. **Cruzamento de baixa (posição comprada):** se `fast[-2] >= slow[-2]` e
   `fast[-1] < slow[-1]`, retorna `EXIT` com motivo `sma_cross_down`.
4. Caso contrário, `HOLD` com motivo `no_signal`.

A estratégia não abre posições vendidas (*short*) e não define alvo de lucro
(*take profit*); a saída ocorre por cruzamento de baixa ou pelo stop.

### Execução na barra seguinte

O sinal é gerado no fechamento da barra `t`, quando o preço de fechamento e os
indicadores já são conhecidos. O simulador executa a decisão na **abertura da
barra `t+1`** — nunca no fechamento da própria barra `t`. Isso evita
**look-ahead bias** (usar informação que ainda não existia no momento da
decisão). Consequências práticas:

- O preço de execução é a abertura seguinte, que pode ser pior (ou melhor) que
  o fechamento do sinal; gaps são possíveis.
- O tamanho da posição é calculado na abertura da barra de execução, com o
  patrimônio marcado a mercado nesse momento, usando a regra de *sizing* e o
  `RiskGuard` configurados.
- Decisões geradas na última barra são descartadas, pois não há barra seguinte
  para executá-las.

### Stop ATR e custos

O stop é um nível de preço calculado no sinal: `close − atr_stop_multiple ×
ATR`. O ATR (suavização de Wilder) mede a volatilidade recente; um stop a 2
ATRs de distância tende a não ser acionado por ruído comum. No simulador do
projeto, o stop é verificado dentro da barra (`low <= stop_loss`); se a barra
abrir abaixo do stop, a referência de execução é o menor entre a abertura e o
stop (ou seja, a abertura), o que modela o risco de gap. Não há stop móvel
(*trailing*) nesta estratégia.

Os custos não podem ficar escondidos: o projeto exige um modelo de custos
explícito, com fonte e data de vigência, e resultados devem declarar qual
modelo foi usado. O `config/costs.toml` fornece um *fallback* padrão que é um
placeholder de custo zero (`assumption_zero_costs`), documentado como
suposição configurável e não como tabela verificada de corretora/bolsa; ele
deve ser substituído por uma tabela documentada e declarado em qualquer
resultado, pois corretagem, emolumentos/taxas da bolsa e slippage incidem a
cada entrada e saída na prática. Quando o modelo define custos, o simulador
aplica slippage ao preço de referência (compra paga `preço × (1 +
slippage_bps/10000)`; venda recebe `preço × (1 − slippage_bps/10000)`) e
calcula comissão e taxas sobre o valor nocional. O exemplo abaixo usa custos
hipotéticos apenas para ilustrar o efeito. Em mercados laterais, o cruzamento
de médias gera **whipsaw**:
entradas e saídas repetidas com pequeno ganho bruto que os custos transformam
em perda.

## Exemplo

Considere barras diárias hipotéticas, `fast_period = 2`, `slow_period = 3`,
`atr_period = 2` e `atr_stop_multiple = 2.0`.

| i | Abertura | Máxima | Mínima | Fechamento | SMA(2) | SMA(3) | ATR(2) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 10,0 | 10,2 | 9,8 | 10,0 | — | — | — |
| 1 | 10,2 | 10,3 | 9,9 | 10,2 | 10,10 | — | — |
| 2 | 10,1 | 10,4 | 10,0 | 10,1 | 10,15 | 10,1000 | 0,40 |
| 3 | 10,2 | 10,3 | 9,9 | 10,2 | 10,15 | 10,1667 | 0,40 |
| 4 | 10,1 | 10,4 | 10,0 | 10,1 | 10,15 | 10,1333 | 0,40 |
| 5 | 10,2 | 10,4 | 10,0 | 10,2 | 10,15 | 10,1667 | 0,40 |
| 6 | 10,5 | 10,8 | 10,1 | 10,5 | 10,35 | 10,2667 | 0,55 |
| 7 | 11,0 | 11,3 | 10,5 | 11,0 | 10,75 | 10,5667 | 0,6750 |
| 8 | 11,4 | 11,7 | 10,9 | 11,4 | 11,20 | 10,9667 | 0,7375 |
| 9 | 11,1 | 11,5 | 11,0 | 11,1 | 11,25 | 11,1667 | 0,6188 |
| 10 | 10,8 | 11,2 | 10,7 | 10,8 | 10,95 | 11,1000 | 0,5594 |
| 11 | 10,5 | 10,9 | 10,4 | 10,5 | 10,65 | 10,8000 | 0,5297 |

**Cálculo do ATR(2) no índice 6:** o primeiro ATR válido está no índice 2, com
a média dos dois primeiros true ranges: `TR_1 = TR_2 = 0,40`, logo `ATR_2 =
0,40`. No índice 6, `TR_6 = max(10,8 − 10,1; |10,8 − 10,2|; |10,1 − 10,2|) =
0,70`; com suavização de Wilder, `ATR_6 = (0,40 × 1 + 0,70) / 2 = 0,55`.

**Sequência das decisões:**

- No índice 4 há um cruzamento de alta no papel: em 3, `fast = 10,15 <=
  slow = 10,1667`; em 4, `fast = 10,15 > slow = 10,1333`. Porém o histórico
  tem 5 barras e `slow + atr = 5`; como `5 <= 5`, a estratégia retorna `HOLD`
  com motivo `insufficient_history`. O sinal é ignorado.
- No índice 6, com 7 barras de histórico (`7 > 5`), a barra 5 tinha
  `fast = 10,15 <= slow = 10,1667` e a barra 6 tem `fast = 10,35 > slow =
  10,2667`: **ENTER_LONG (`sma_cross_up`)**.
- **Stop:** `10,50 − 2,0 × 0,55 = 10,50 − 1,10 = 9,40` (o simulador arredonda
  para 8 casas: `9.40000000`).
- **Entrada:** execução na abertura da barra 7, a **11,00**. O stop de 9,40
  fica abaixo da entrada. As mínimas das barras 7 a 10 (10,5; 10,9; 11,0;
  10,7) não atingem 9,40, então o stop não é acionado.
- No índice 10, a barra 9 tinha `fast = 11,25 >= slow = 11,1667` e a barra 10
  tem `fast = 10,95 < slow = 11,10`: **EXIT (`sma_cross_down`)**.
- **Saída:** execução na abertura da barra 11, a **10,50**.

**Resultado com custos hipotéticos** (100 unidades; comissão 10 bps + taxas
3 bps sobre o nocional; slippage 5 bps no preço, por lado):

```
Compra: preço de execução = 11,00 × (1 + 0,0005) = 11,0055
        nocional = 100 × 11,0055 = 1.100,55
        custos = 0,0013 × 1.100,55 = 1,430715
        débito total = 1.101,980715
Venda:  preço de execução = 10,50 × (1 − 0,0005) = 10,49475
        nocional = 100 × 10,49475 = 1.049,475
        custos = 0,0013 × 1.049,475 = 1,3643175
        crédito líquido = 1.048,1106825
```

Resultado bruto = `(10,49475 − 11,0055) × 100 = −R$ 51,075`.
Resultado líquido = `−51,075 − 1,430715 − 1,3643175 = −R$ 53,8700325`
(≈ **−R$ 53,87**), ou **−4,89%** sobre o nocional de entrada (R$ 1.100,55).
Sem custos, a queda de 11,00 para 10,50 seria −4,55%; os custos (R$ 2,80 no
total) adicionam aproximadamente 0,34 ponto percentual. Note que comprar no
fechamento do sinal (10,50) e vender no fechamento do sinal de saída (10,80)
pareceria lucro (10,80 / 10,50 − 1 = +2,86%), mas esses preços não estavam
disponíveis para execução no momento do sinal: contabilizá-los seria
look-ahead bias.

## Erros comuns

- **Executar no fechamento da barra do sinal.** O fechamento só é conhecido no
  fim da barra; a execução realista ocorre na abertura seguinte (ou depois).
  Usar o fechamento da mesma barra cria look-ahead e melhora artificialmente o
  resultado, como no exemplo (+2,86% versus −4,55%).
- **Ignorar custos e slippage (ou usar o fallback de custo zero sem
  declará-lo).** Cada cruzamento gera duas ordens; spread, corretagem, taxas e
  slippage transformam pequenas oscilações em prejuízo. Custos são uma
  hipótese explícita: declare o modelo usado (inclusive o placeholder de custo
  zero) e prefira uma tabela documentada com fonte e vigência. No exemplo, os
  custos hipotéticos somaram R$ 2,80 e ampliaram a perda.
- **Esquecer o whipsaw.** Em mercados laterais as médias se cruzam
  repetidamente; sem filtro ou gestão de risco, a estratégia acumula perdas
  pequenas e frequentes.
- **Usar histórico insuficiente.** A regra exige `len(bars) > slow_period +
  atr_period`; sinais antes disso são descartados (`insufficient_history`).
  Ignorar isso usa indicadores sem warm-up (NaN ou instáveis).
- **Escolher períodos pelo melhor backtest.** Muitas combinações de
  `fast_period`, `slow_period` e `atr_stop_multiple` produzem resultados
  diferentes; escolher a melhor no histórico é sobreajuste. Teste em dados
  fora da amostra e prefira parâmetros robustos, não ótimos.
- **Achar que o stop garante o preço exato.** Se a barra abrir abaixo do stop
  (gap), a execução ocorre na abertura, pior que o nível do stop; e o stop
  também pode ser acionado por um movimento intradiário seguido de reversão.
- **Confundir stop fixo com trailing stop.** Nesta estratégia o stop é
  calculado no sinal de entrada e não acompanha o preço.
- **Esquecer que a estratégia é só long.** Cruzamentos de baixa servem para
  sair de posições compradas, não para abrir vendas; implementar short exige
  suporte do simulador e regras de margem.
- **Ignorar regime de mercado.** Estratégias de tendência costumam sofrer em
  lateralidade e em reversões bruscas; avalie o contexto e o drawdown.

## Exercícios

1. Calcule o stop ATR para fechamento de 20,00, ATR = 0,80 e
   `atr_stop_multiple = 2.0`.
   **Resposta:** `20,00 − 2,0 × 0,80 = 20,00 − 1,60 = 18,40`.

2. Em uma barra, a SMA rápida anterior era 10,15 e a lenta, 10,17; na barra
   atual, a rápida é 10,35 e a lenta, 10,27. A posição está plana e há
   histórico suficiente. Qual é a decisão?
   **Resposta:** como `10,15 <= 10,17` e `10,35 > 10,27`, houve cruzamento de
   alta: `ENTER_LONG` (`sma_cross_up`), com stop calculado pelo fechamento da
   barra atual menos o múltiplo do ATR; a execução ocorre na abertura da barra
   seguinte.

3. Por que o motor executa o sinal na abertura da barra seguinte e não no
   fechamento da barra que gerou o sinal?
   **Resposta:** porque o fechamento e os indicadores da barra só são
   conhecidos quando a barra termina. Executar no mesmo fechamento usaria
   informação indisponível no momento da decisão (look-ahead bias) e não seria
   reproduzível na prática; a abertura seguinte é o primeiro preço negociável.

4. Uma estratégia faz 40 operações completas por ano, com custo total de ida
   e volta de 0,30% por operação. Qual é o arrasto aproximado de custos no
   ano? Se o retorno bruto for 12%, qual o retorno líquido aproximado?
   **Resposta:** arrasto aproximado = 40 × 0,30% = **12% ao ano** em termos
   simples; aplicando ao bruto: 1,12 × (1 − 0,12) − 1 = 1,12 × 0,88 − 1 =
   0,9856 − 1 ≈ **−1,44%** (ou cerca de 0% em aritmética simples: 12% − 12%).
   O exemplo mostra como o giro alto destrói retornos.

5. O que acontece se, no dia seguinte ao sinal, a barra abrir abaixo do stop
   de uma posição comprada? E se o mínimo da barra tocar o stop e depois o
   preço fechar acima dele?
   **Resposta:** se abrir abaixo do stop, a referência de execução é a
   abertura (pior que o stop), modelando o risco de gap. Se o mínimo tocar o
   stop durante a barra, o stop é executado mesmo que o fechamento seja
   posteriormente superior — não é possível saber a trajetória intradiária com
   apenas OHLC.

## Fontes

- Documentação interna da estratégia e do motor:
  `src/marketlab/analysis/indicators.py` (`sma`, `atr`),
  `src/marketlab/analysis/registry.py` (`INDICATORS["sma"]`,
  `INDICATORS["atr"]`), plano do MVP
  `docs/superpowers/plans/2026-12-31-financial-market-lab-mvp.md` (Tasks 16 e
  17), `src/marketlab/backtest/costs.py` e `config/costs.toml` (fallback
  `assumption_zero_costs`, placeholder configurável).
- Wilder, J. W. (1978). *New Concepts in Technical Trading Systems*. Trend
  Research.
- Murphy, J. J. (1999). *Technical Analysis of the Financial Markets*. New York
  Institute of Finance.

*Este conteúdo é educacional e não constitui recomendação de investimento. Rentabilidade passada não garante resultados futuros.*
