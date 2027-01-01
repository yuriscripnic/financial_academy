---
title: Índice de Força Relativa (RSI)
category: technical-analysis
---

## Explicação

O Índice de Força Relativa (RSI, do inglês *Relative Strength Index*) é um
oscilador entre 0 e 100 que compara a magnitude média das altas com a
magnitude média das quedas em uma janela de `N` barras. O parâmetro `period`
padrão é 14.

### Fórmula (suavização de Wilder)

Seja `P_t` o preço de fechamento e `Δ_t = P_t − P_{t−1}` a variação da barra
`t`. Definem-se o ganho e a perda da barra:

```
G_t = max(Δ_t, 0)
L_t = max(−Δ_t, 0)
```

A semente, no índice `t = N`, é a média simples das `N` primeiras variações
(`Δ_1` a `Δ_N`):

```
GA_N = (G_1 + ... + G_N) / N
PA_N = (L_1 + ... + L_N) / N
```

Para `t > N`, usa-se a suavização de Wilder (equivalente a uma EMA com
`α = 1/N`):

```
GA_t = ((N − 1) × GA_{t−1} + G_t) / N
PA_t = ((N − 1) × PA_{t−1} + L_t) / N
RS_t = GA_t / PA_t
RSI_t = 100 − 100 / (1 + RS_t)
```

### Casos de borda e warm-up

- **Warm-up:** as `N` primeiras barras ficam vazias (`NaN`); o primeiro valor
  surge no índice `N` (a partir da `(N+1)`-ésima barra). São necessárias
  `N + 1` barras.
- **Zero perdas:** se `PA = 0` e `GA > 0`, o RSI é 100 (não há divisão por
  zero).
- **Zero ganhos e zero perdas:** se `GA = 0` e `PA = 0` (preços constantes), o
  RSI é 50.
- **Unidade:** índice adimensional de 0 a 100.

Essas regras são exatamente as implementadas em `rsi(close, period=14)` no
módulo `src/marketlab/analysis/indicators.py` e documentadas em
`INDICATORS["rsi"]`.

### Sobrecompra e sobrevenda

Convencionalmente, leituras acima de 70 sugerem "sobrecompra" e abaixo de 30,
"sobrevenda". Esses limiares são heurísticos e **não** são sinais automáticos:
em tendências fortes, o RSI pode permanecer acima de 70 (ou abaixo de 30) por
muitas barras enquanto o preço continua subindo (ou caindo). O RSI mede a
velocidade relativa dos movimentos; não mede tendência nem prevê reversão.

### Limitações

- A suavização de Wilder difere de um RSI calculado com média simples; os
  valores não são idênticos.
- Períodos curtos geram mais ruído e oscilações extremas; períodos longos
  reagem com mais atraso.
- O cálculo é aproximação em ponto flutuante.
- Divergências e limiares dependem do contexto de mercado e não constituem
  recomendação.

## Exemplo

Considere `period = 2` e os fechamentos `10`, `11`, `10,5`, `11,5`, `12`.
As variações são: `Δ_1 = +1,0`, `Δ_2 = −0,5`, `Δ_3 = +1,0`, `Δ_4 = +0,5`.
Ganhos: `1,0; 0; 1,0; 0,5`. Perdas: `0; 0,5; 0; 0`.

**Semente no índice 2** (média das duas primeiras variações):

```
GA_2 = (1,0 + 0) / 2 = 0,50
PA_2 = (0 + 0,5) / 2 = 0,25
RS_2 = 0,50 / 0,25 = 2,00
RSI_2 = 100 − 100 / (1 + 2) = 66,6667 ≈ 66,67
```

**Índice 3** (`Δ_3 = +1,0`, suavização de Wilder):

```
GA_3 = ((2 − 1) × 0,50 + 1,0) / 2 = 0,75
PA_3 = ((2 − 1) × 0,25 + 0,0) / 2 = 0,125
RS_3 = 0,75 / 0,125 = 6,00
RSI_3 = 100 − 100 / (1 + 6) = 85,7143 ≈ 85,71
```

**Índice 4** (`Δ_4 = +0,5`):

```
GA_4 = (1 × 0,75 + 0,50) / 2 = 0,625
PA_4 = (1 × 0,125 + 0,0) / 2 = 0,0625
RS_4 = 0,625 / 0,0625 = 10,00
RSI_4 = 100 − 100 / (1 + 10) = 90,9091 ≈ 90,91
```

Os índices 0 e 1 permanecem `NaN`. Os valores `66,67`, `85,71` e `90,91`
correspondem aos testes do projeto para essa série.

## Erros comuns

- **Vender automaticamente com RSI > 70 ou comprar com RSI < 30.** Em
  tendências fortes o indicador pode ficar extremo por longos períodos; o
  preço pode continuar na mesma direção.
- **Usar o RSI antes do warm-up.** Com `period = 14`, as 14 primeiras barras
  são `NaN`; o primeiro valor válido está no índice 14 (15ª barra).
- **Confundir Wilder com média simples.** As duas variantes produzem valores
  diferentes; compare apenas com a mesma definição.
- **Usar período curto demais.** `period = 2` reage rapidamente, mas gera
  ruído e leituras extremas frequentes, como no exemplo acima.
- **Achar que RSI 100 é erro de cálculo.** É o caso previsto de `PA = 0` com
  `GA > 0`; se ambos forem zero, o resultado é 50, não 100.
- **Ignorar o contexto.** O RSI não substitui análise de tendência, liquidez,
  custos ou gestão de risco, e não é sinal de compra ou venda por si só.
- **Comparar séries desalinhadas.** Use o mesmo timeframe, índice e tratamento
  de proventos/desdobramentos; o resultado é aproximação em ponto flutuante.

## Exercícios

1. Calcule o RSI(2) para os fechamentos `10`, `10,5`, `10,0`.
   **Resposta:** `Δ_1 = +0,5` e `Δ_2 = −0,5`; semente no índice 2:
   `GA = (0,5 + 0) / 2 = 0,25`; `PA = (0 + 0,5) / 2 = 0,25`; `RS = 1`;
   `RSI = 100 − 100 / 2 = 50,00`.

2. Calcule o RSI(2) para `10`, `11`, `12`.
   **Resposta:** `Δ_1 = Δ_2 = +1,0`; `GA = 1,0`; `PA = 0`; como `PA = 0` e
   `GA > 0`, o RSI é **100**.

3. Calcule o RSI(2) para `10`, `10`, `10`.
   **Resposta:** `GA = PA = 0`; pela regra de borda, o RSI é **50**.

4. Quantas barras são necessárias para obter o primeiro valor do RSI(14) e
   quais valores são `NaN`?
   **Resposta:** são necessárias 15 barras; os índices 0 a 13 (14 primeiras
   barras) são `NaN` e o primeiro valor válido está no índice 14.

5. Explique por que "RSI > 70" não é sinônimo de "vender agora".
   **Resposta:** o RSI mede a proporção recente de ganhos versus perdas; em
   tendências de alta fortes ele pode permanecer acima de 70 enquanto o preço
   segue subindo. O limiar é heurístico, depende do período e do regime de
   mercado, e não constitui recomendação.

## Fontes

- Documentação interna: `src/marketlab/analysis/indicators.py` (`rsi`) e
  `src/marketlab/analysis/registry.py` (`INDICATORS["rsi"]`).
- Wilder, J. W. (1978). *New Concepts in Technical Trading Systems*. Trend
  Research.
- Murphy, J. J. (1999). *Technical Analysis of the Financial Markets*. New York
  Institute of Finance.

*Este conteúdo é educacional e não constitui recomendação de investimento. Rentabilidade passada não garante resultados futuros.*
