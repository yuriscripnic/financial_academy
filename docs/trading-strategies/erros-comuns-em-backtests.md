---
title: Erros comuns em backtests
category: trading-strategies
---

## Explicação

Um *backtest* simula uma estratégia sobre dados históricos. Ele responde "o
que teria acontecido se..." e não "o que vai acontecer". Resultados inflados
quase sempre vêm de erros metodológicos, não de estratégias superiores. Os
principais estão descritos abaixo, cada um com um exemplo.

### Viés de look-ahead

Ocorre quando a simulação usa informação que não estava disponível no momento
da decisão. Exemplo: calcular um indicador com o fechamento da barra `t` e
comprar nesse mesmo fechamento. Como o fechamento só é conhecido no fim da
barra, isso é impossível na prática e melhora o resultado artificialmente. O
correto é decidir com os dados até `t` e executar na abertura de `t+1` (ou
seguir a regra de execução escolhida, sempre posterior à informação). Outros
casos: usar o resultado de balanços antes da data de divulgação, escolher ações
com base no que se sabe hoje sobre o futuro da empresa ou usar o máximo/mínimo
da barra para decidir antes de o preço ser conhecido.

### Viés de sobrevivência (survivorship bias)

Ocorre ao testar apenas ativos que existem **hoje**. Empresas que faliram,
foram incorporadas ou deixaram de listar ficam fora da amostra, mas estavam
disponíveis no passado. Exemplo: testar uma carteira de ações do Ibovespa atual
nos últimos 10 anos e ignorar as empresas que saíram do índice por mau
desempenho. A média histórica calculada fica enviesada para cima. A correção é
usar o universo **point-in-time** (o que existia em cada data), incluindo
ativos deslistados, com seus preços e eventos.

### Custos escondidos

Ignorar corretagem, emolumentos, taxas, spread, slippage, impostos e custódia
faz estratégias de alta frequência parecerem lucrativas. Exemplo: uma
estratégia com 10 operações completas por ano e custo total de 0,30% por
operação tem arrasto de 10 × 0,30% = 3% ao ano. Um retorno bruto de 12% cai
para (1,12 × 0,97 − 1) = 8,64% líquido — diferença de 3,36 pontos percentuais.
No projeto, os custos são explícitos em um modelo com fonte e data de vigência
(`backtest/costs.py`), e o slippage é aplicado de forma adversa ao preço.

### Sobreajuste e sensibilidade a parâmetros

Sobreajuste (*overfitting*) é calibrar parâmetros para o passado até que o
resultado pareça ótimo, capturando ruído em vez de um padrão. Exemplo: testar
100 combinações de período de SMA e escolher a que rendeu +40%; se combinações
vizinhas (período ±1) rendem entre −5% e +8% e na amostra fora do período
escolhido o ganho médio é +2%, o resultado escolhido é frágil. Uma superfície
de resultado é robusta quando os parâmetros próximos têm desempenho
semelhante; não quando existe um único pico isolado. Separe dados de
treino/calibração e de validação (*out-of-sample*), prefira menos parâmetros e
reporte a distribuição dos resultados, não apenas o melhor.

### Amostra pequena

Poucas operações produzem estatísticas instáveis: uma única operação ou um
único período de mercado pode dominar o resultado. Exemplo: cinco operações
com retornos `+50%`, `−5%`, `−8%`, `−6%` e `−4%` têm média `+5,4%`
(`27 / 5`). Removendo a operação de `+50%`, a média das outras quatro é
`−5,75%` (`−23 / 4`): o sinal muda. Exija um número suficiente de operações,
distribuídas por diferentes regimes de mercado, e analise dispersão, drawdown e
concentração dos resultados. Cuidado ainda com dinastias de parâmetros e
operações sobrepostas (correlação entre trades).

### Data snooping (mineração de dados)

Data snooping é procurar exaustivamente por padrões nos dados até encontrar um
que funcione. Exemplo: testar 50 estratégias diferentes; mesmo que nenhuma
tenha habilidade real, algumas parecerão lucrativas por puro acaso, e a
"melhor" será escolhida e reportada como descoberta. Quanto mais testes foram
feitos, maior a chance de um falso positivo — e mais forte deve ser a
validação fora da amostra. Evite escolher a regra depois de olhar o resultado,
defina a hipótese antes e corrija a interpretação para múltiplos testes.

### Proventos e desdobramentos

Preços brutos caem em datas ex-dividendo, ex-JCP e em desdobramentos
(*splits*) ou agrupamentos (*inplits*). Ignorar isso cria perdas ou ganhos
falsos. Exemplo de split 2:1: 100 ações a R$ 20,00 = R$ 2.000,00; após o split,
o preço vira R$ 10,00 e a quantidade dobra para 200 ações, mantendo
R$ 2.000,00. Sem ajustar a quantidade, o simulador mostraria 100 × R$ 10,00 =
R$ 1.000,00, uma perda falsa de 50%. Exemplo de provento: 100 ações a R$ 20,00
pagam R$ 1,00 por ação e o preço ex-dividendo cai para R$ 19,00; com os
R$ 100,00 recebidos, o patrimônio continua R$ 2.000,00 (100 × 19 + 100).
Ignorar o dividendo mostraria −5% de retorno. O projeto aplica eventos
corporativos ao preço/quantidade e registra dividendos em caixa.

### Efeitos cambiais

Resultados de ativos estrangeiros dependem da moeda de referência. Exemplo: um
ativo sobe 10% em dólar, mas o real se valoriza e o câmbio USD/BRL cai de
R$ 5,00 para R$ 4,50. Em reais, o retorno é `(1 + 0,10) × (4,50 / 5,00) − 1 =
0,99 − 1 = −1%`. Reportar o ganho em dólar como se fosse em reais engana o
investidor brasileiro; o inverso também ocorre (um ativo em queda pode gerar
ganho em reais se o dólar subir). O projeto registra a conversão cambial e a
taxa usada (PTAX/BCB ou taxa configurada), considerando a moeda de referência.

### Desempenho passado não garante resultados futuros

Um backtest é uma amostra de um único caminho histórico. Regimes de mercado,
juros, inflação, regulação, liquidez e participantes mudam; uma estratégia
que funcionou em uma tendência pode falhar em lateralidade ou em uma crise.
Além disso, o resultado depende de eventos raros (crises, gaps) que podem não
aparecer na amostra. Por isso, avalie também risco (volatilidade, drawdown
máximo, concentração), estabilidade entre períodos e custos de oportunidade, e
trate qualquer resultado como evidência condicional — nunca como promessa.
A frase "rentabilidade passada não garante resultados futuros" é uma
advertência padrão de reguladores e não é formalidade.

### Outros erros frequentes

- **Liquidez e tamanho de posição:** assumir que uma ordem grande executa no
  preço de tela sem impacto ou slippage.
- **Impostos:** ignorar IR sobre ganhos, IRRF e regras de isenção; o resultado
  líquido é menor que o bruto.
- **Benchmark inadequado:** comparar uma estratégia em BRL com um índice em
  USD sem ajustar câmbio e risco; para renda fixa no Brasil, o CDI é uma
  referência comum, e o Tesouro IPCA+ serve a objetivos reais.
- **Qualidade dos dados:** misturar séries ajustadas e não ajustadas, usar
  barras duplicadas ou ausentes, preços de fechamento fora do horário de
  sessão e fusos errados.
- **Restrições de execução:** ignorar horários de sessão, limites de negociação
  e indisponibilidade de *short*; no projeto, posições vendidas só existem
  para instrumentos marcados como *shortable* e com custos de aluguel quando
  modelados.
- **Mudar a regra após ver o resultado:** cada ajuste feito após observar o
  backtest consome graus de liberdade e aumenta o sobreajuste.

## Exemplo

Painel numérico hipotético que mostra, passo a passo, como cada erro distorce
o resultado. Considere uma aplicação de R$ 2.000,00 em 100 ações a R$ 20,00.

1. **Split 2:1 sem ajuste:** o preço passa a R$ 10,00 e a quantidade correta
   dobra para 200 ações. Valor correto = 200 × 10,00 = R$ 2.000,00 (0%).
   Sem ajustar a quantidade: 100 × 10,00 = R$ 1.000,00 (−50% falso).
2. **Dividendo ignorado:** após o split, cada ação paga R$ 1,00 e o preço
   ex-dividendo cai de R$ 10,00 para R$ 9,00. Caixa recebido = 200 × 1,00 =
   R$ 200,00; patrimônio = 200 × 9,00 + 200,00 = R$ 2.000,00 (0%). Olhando só
   o preço (200 × 9,00 = R$ 1.800,00), o retorno apareceria como −10%.
3. **Look-ahead:** um sinal gerado no fechamento de R$ 10,00 executa na
   abertura seguinte a R$ 10,30. Comprar ao fechamento de R$ 10,00 reduz o
   custo de entrada em 3% (10,30 / 10,00 = 1,03) de forma irreal: gera
   vantagem fictícia a cada entrada.
4. **Custos ignorados:** retorno bruto de 12% ao ano com 10 operações completas
   e custo de 0,30% por operação → arrasto simples de 10 × 0,30% = 3,0%.
   Líquido = 1,12 × (1 − 0,03) − 1 = 1,0864 − 1 = **8,64%** (perda de 3,36
   pontos percentuais em relação ao bruto).
5. **Viés de sobrevivência:** universo de 11 empresas, sendo 10 sobreviventes
   com retorno médio de +10% e 1 que faliu com −100%. Média correta com peso
   igual = (10 × 10% + (−100%)) / 11 = 0 / 11 = **0%**. Usando só as 10
   sobreviventes, a média seria **+10%** — superestimação de 10 pontos
   percentuais.
6. **Sobreajuste:** 100 combinações de parâmetros; a melhor rende +40% na
   amostra, mas vizinhas (período ±1) rendem de −5% a +8% e a média fora da
   amostra é +2%. O +40% é provavelmente ruído selecionado, não vantagem.
7. **Amostra pequena:** retornos `+50%`, `−5%`, `−8%`, `−6%`, `−4%`. Média =
   (50 − 5 − 8 − 6 − 4) / 5 = 27 / 5 = **+5,4%**. Sem a melhor operação:
   (−5 − 8 − 6 − 4) / 4 = −23 / 4 = **−5,75%**. Uma única operação inverte o
   sinal.
8. **Câmbio:** ativo em USD sobe 10%, mas o câmbio USD/BRL cai de R$ 5,00 para
   R$ 4,50. Retorno em BRL = (1 + 0,10) × (4,50 / 5,00) − 1 = 0,99 − 1 =
   **−1%**. O ganho em dólar não é o ganho em reais.
9. **Data snooping:** testar 50 estratégias sem habilidade real e adotar 5% de
   significância produz, em média, 50 × 5% = 2,5 "resultados positivos" por
   acaso. O melhor backtest precisa ser validado fora da amostra.

## Erros comuns

- **Confundir backtest com previsão.** Um bom resultado histórico é uma
  hipótese a testar, não uma garantia de lucro futuro.
- **Escolher o melhor entre muitos testes sem corrigir o viés de seleção.**
  Quanto mais combinações, maior a chance de encontrar um resultado atraente
  por acaso (sobreajuste e data snooping).
- **Executar decisões com dados da mesma barra.** Qualquer indicador calculado
  com o fechamento atual só pode gerar execução na abertura seguinte ou depois.
- **Testar apenas ativos que sobreviveram.** Inclua deslistados, incorporados
  e empresas que faliram no universo histórico.
- **Ignorar custos, impostos e slippage.** Estratégias de giro alto são as
  mais afetadas; o custo deve ter fonte e data de vigência explícitas.
- **Não tratar splits, bonificações, dividendos e JCP.** Preços brutos e
  quantidades devem ser ajustados, e proventos devem entrar no caixa.
- **Decidir com amostra pequena ou período único.** Poucos trades ou um único
  regime de mercado tornam as estatísticas frágeis; uma operação pode dominar
  a média.
- **Olhar só o retorno.** Ignorar volatilidade, drawdown máximo, concentração,
  número de operações e exposição cambial distorce a avaliação de risco.
- **Misturar moedas sem conversão.** Reportar retorno em USD, BRL ou outra
  moeda exige registrar a taxa de câmbio usada e a data.
- **Ignorar liquidez e capacidade.** Posições grandes podem não ser executadas
  no preço simulados; ordens podem mover o mercado.

## Exercícios

1. Uma estratégia usa o fechamento da barra `t` para calcular o sinal e compra
   nesse mesmo fechamento. Qual viés isso representa e como corrigir?
   **Resposta:** viés de look-ahead. O fechamento só é conhecido no fim da
   barra; a decisão deve ser executada na abertura da barra seguinte (ou em
   preço posterior), nunca no próprio fechamento que gerou o sinal.

2. Um backtest mostra retorno bruto de 15% ao ano com 20 operações completas e
   custo de 0,25% por operação. Qual o retorno líquido aproximado?
   **Resposta:** arrasto = 20 × 0,25% = 5%; líquido = 1,15 × (1 − 0,05) − 1 =
   1,0925 − 1 = **9,25%**. A diferença é de 5,75 pontos percentuais.

3. Um ativo estrangeiro rende +8% em dólar e o câmbio USD/BRL cai de R$ 5,20
   para R$ 4,94. Qual o retorno em reais?
   **Resposta:** (1,08) × (4,94 / 5,20) − 1 = 1,08 × 0,95 − 1 = 1,026 − 1 =
   **+2,60%**.

4. Em um universo de 20 ações, 19 tiveram retorno de +10% e uma faliu
   (−100%). Qual a média com peso igual e quanto o viés de sobrevivência
   superestima o resultado?
   **Resposta:** média correta = (19 × 10% − 100%) / 20 = (190% − 100%) / 20 =
   90% / 20 = **4,5%**. Usando só as 19 sobreviventes, a média seria 10%,
   superestimação de **5,5 pontos percentuais**.

5. Você comprou 100 ações a R$ 30,00; houve um split 3:1 (o preço cai para
   R$ 10,00). Qual a quantidade e o valor corretos após o split? O que um
   simulador sem ajuste mostraria?
   **Resposta:** quantidade = 100 × 3 = 300 ações; valor = 300 × R$ 10,00 =
   R$ 3.000,00 (igual ao investimento inicial). Sem ajuste: 100 × R$ 10,00 =
   R$ 1.000,00, uma perda falsa de 66,67%.

6. Por que 5 operações com retornos `+50%`, `−5%`, `−8%`, `−6%` e `−4%` não
   sustentam a conclusão de que a estratégia é lucrativa?
   **Resposta:** a média é +5,4% (27 / 5), mas depende inteiramente da
   operação de +50%; sem ela, a média é −5,75% (−23 / 4). A amostra é pequena
   e sensível a um único resultado; são necessárias mais operações e regimes
   distintos, além de análise de risco.

## Fontes

- Bailey, D. H., Borwein, J., López de Prado, M., & Zhu, Q. J. (2014).
  *Pseudo-Mathematics and Financial Charlatanism: The Effects of Backtest
  Overfitting on Out-of-Sample Performance*. Notices of the AMS, 61(5),
  458–471.
- López de Prado, M. (2018). *Advances in Financial Machine Learning*. Wiley.
- Elton, E. J., Gruber, M. J., Brown, S. J., & Goetzmann, W. N. *Modern
  Portfolio Theory and Investment Analysis*. Wiley (survivorship bias).
- U.S. Securities and Exchange Commission — Investor.gov, advertência de que
  desempenho passado não garante resultados futuros: https://www.investor.gov
- B3 — proventos e eventos corporativos: https://www.b3.com.br
- Banco Central do Brasil — taxas de câmbio (PTAX): https://www.bcb.gov.br
- Documentação do projeto: `src/marketlab/backtest/costs.py` (modelos de custo
  explícitos), `src/marketlab/case_study/service.py` (tratamento de proventos,
  splits e câmbio) e `docs/superpowers/specs/2026-12-31-financial-market-lab-design.md`
  (limitações e vieses conhecidos).

*Este conteúdo é educacional e não constitui recomendação de investimento. Rentabilidade passada não garante resultados futuros.*
