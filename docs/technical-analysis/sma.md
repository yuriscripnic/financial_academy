---
title: Média Móvel Simples (SMA)
category: technical-analysis
---

## Explicação

A Média Móvel Simples (SMA, do inglês *Simple Moving Average*) calcula a média
aritmética dos `N` últimos preços de fechamento. Ela suaviza o ruído de curto
prazo e ajuda a visualizar a direção predominante do preço.

A fórmula, com `P` representando o preço de fechamento e `N` o parâmetro
`period` (número de barras), é:

```
SMA_t = (1/N) × (P_t + P_{t-1} + ... + P_{t-N+1})
```

Propriedades práticas:

- **Warm-up:** a média só existe quando há `N` observações. As `N-1` primeiras
  barras ficam vazias (`NaN`). Com `N = 3`, o primeiro valor válido está na
  terceira barra (índice 2, começando em zero).
- **Unidade:** o resultado tem a mesma unidade do preço (por exemplo, BRL).
- **Peso igual:** todas as barras da janela têm o mesmo peso; um preço antigo
  só deixa de contar quando sai da janela.
- **Efeito de borda:** a entrada e a saída de uma barra podem mudar o valor da
  média mesmo que o preço atual não mude.
- **Atraso:** por ser uma média de preços passados, a SMA reage com atraso a
  reversões e rompimentos.

No projeto, a função `sma(close, period)` em `src/marketlab/analysis/indicators.py`
usa uma janela rolante de exatamente `period` barras (`min_periods=period`),
preserva o índice da série e retorna uma aproximação em ponto flutuante. Ela é
documentada no registro `INDICATORS["sma"]`.

### Leitura em tendência e em lateralidade

Em uma **tendência** de alta, os preços costumam ficar acima de uma SMA que
sobe; em tendência de baixa, ficam abaixo de uma SMA que desce. Em
**lateralidade**, o preço cruza a média com frequência e a SMA não indica
direção: isso gera sinais falsos (whipsaw). A SMA é um indicador atrasado e
não constitui, isoladamente, sinal de compra ou de venda.

## Exemplo

Considere os fechamentos `10`, `11`, `12`, `11`, `13` e `period = 3`.

| Índice | Fechamento | Janela de 3 barras | SMA |
|---:|---:|---|---:|
| 0 | 10 | — (faltam barras) | NaN |
| 1 | 11 | — (faltam barras) | NaN |
| 2 | 12 | 10, 11, 12 | (10 + 11 + 12) / 3 = **11,00** |
| 3 | 11 | 11, 12, 11 | (11 + 12 + 11) / 3 = 34 / 3 = **11,3333** |
| 4 | 13 | 12, 11, 13 | (12 + 11 + 13) / 3 = 36 / 3 = **12,00** |

Passo a passo do índice 3: a janela descarta o fechamento 10 do índice 0 e
inclui o fechamento 11 do índice 3, resultando em `34 / 3 = 11,333333...`.
No índice 4, a janela passa a ser `12, 11, 13`, com média `12,00`. Observe o
atraso: o preço subiu de 11 para 13, mas a SMA ainda está em 12.

## Erros comuns

- **Usar a SMA antes do warm-up.** Com `period = 3`, os índices 0 e 1 são
  `NaN`; preencher esses valores com zero ou com o primeiro preço cria
  sinais artificiais. O correto é aguardar `N` barras.
- **Tratar a média como previsão.** A SMA resume o passado; ela não projeta o
  preço futuro.
- **Ignorar lateralidade.** Em mercados sem tendência, cruzamentos frequentes
  da média geram whipsaw e custos de transação.
- **Esquecer o efeito de borda.** A saída de um preço alto (ou baixo) da
  janela pode derrubar (ou elevar) a média sem qualquer movimento novo do
  preço.
- **Escolher o período olhando o resultado passado.** Períodos diferentes
  produzem curvas diferentes; ajustar `N` ao histórico é uma forma de
  sobreajuste (overfitting).
- **Misturar séries desalinhadas.** Preço e média precisam compartilhar o
  mesmo índice, timeframe e tratamento de proventos/desdobramentos.
- **Ignorar arredondamento.** O cálculo é aproximação em ponto flutuante e os
  valores exibidos podem ter diferenças mínimas na última casa decimal.

## Exercícios

1. Calcule a SMA(3) para os fechamentos `4, 6, 5, 7, 8`.
   **Resposta:** índice 0 = NaN; índice 1 = NaN; índice 2 = (4 + 6 + 5) / 3 =
   5,00; índice 3 = (6 + 5 + 7) / 3 = 6,00; índice 4 = (5 + 7 + 8) / 3 =
   20 / 3 ≈ 6,6667.

2. Por que `sma(close, 10)` devolve uma série toda `NaN` quando `close` tem
   apenas 6 barras?
   **Resposta:** porque a janela exige 10 barras (`min_periods=10`); o primeiro
   valor válido só aparece na 10ª barra. Com 6 barras, nenhuma janela completa
   existe.

3. Para a série `10, 11, 12, 11, 20` com `period = 3`, calcule a SMA nos
   índices 3 e 4 e explique o efeito de borda.
   **Resposta:** índice 3 = (11 + 12 + 11) / 3 = 11,3333; índice 4 =
   (12 + 11 + 20) / 3 = 43 / 3 = 14,3333. O salto de 11,3333 para 14,3333
   decorre da entrada de 20 e da saída de 11 da janela (11, 12, 11 → 12, 11, 20).

4. Um preço fecha em 100, 101, 102, 101, 100 e depois permanece em 100 por
   muitas barras com `period = 3`. Descreva o que acontece com a SMA e por que
   isso ilustra o atraso do indicador.
   **Resposta:** a SMA sobe até refletir os 102 e depois desce gradualmente até
   100 conforme as barras altas saem da janela; ela reage depois do preço, não
   antecipadamente.

5. Em que situação uma SMA curta e uma SMA longa produzem muitos sinais
   falsos? Explique o termo whipsaw.
   **Resposta:** em mercados laterais, quando o preço oscila em torno das
   médias e provoca cruzamentos repetidos. Whipsaw é a sequência de entradas e
   saídas rápidas com pequeno ganho ou prejuízo, geralmente acentuada por
   custos e slippage.

## Fontes

- Documentação interna do indicador: `src/marketlab/analysis/indicators.py` e
  `src/marketlab/analysis/registry.py` (`INDICATORS["sma"]`).
- Murphy, J. J. (1999). *Technical Analysis of the Financial Markets*. New York
  Institute of Finance.

*Este conteúdo é educacional e não constitui recomendação de investimento. Rentabilidade passada não garante resultados futuros.*
