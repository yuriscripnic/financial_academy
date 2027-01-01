---
title: "Criptomoedas: mercado spot, custódia e riscos"
category: financial-products
---

## Explicação

Criptomoedas são ativos digitais transferidos e registrados em redes
*blockchain*, sem uma autoridade central obrigatória. Neste curso o foco é o
mercado **spot**: o investidor compra e passa a deter a unidade do ativo (por
exemplo, BTC), sem alavancagem e sem obrigação de margem.

### Mercado spot, 24 horas por dia, 7 dias por semana

O mercado de criptomoedas funciona **24/7** em exchanges globais: não há
horário de fechamento nem sessão única como na B3. Isso traz vantagens
(liquidez em qualquer horário) e riscos: preços podem se mover durante a
madrugada e em finais de semana, quando você não está acompanhando, e a
liquidez varia ao longo do dia e entre pares. O mercado também não possui
mecanismos de interrupção equivalentes aos de bolsas tradicionais.

### Unidades fracionárias e moeda de cotação

Criptomoedas são divisíveis em frações muito pequenas: 1 BTC equivale a
100.000.000 de satoshis, e as exchanges permitem comprar frações (por exemplo,
0,001 BTC), respeitando precisões e tamanhos mínimos definidos por cada
plataforma (filtros de lote e de nocional mínimo). O preço é cotado em
uma **moeda de cotação**: pares como BTC/USDT ou BTC/BRL. Atenção:

- **USDT não é dinheiro garantido.** É uma *stablecoin* que busca paridade com
  o dólar americano, mas pode descolar do par e carrega risco do emissor.
- **Preço em USDT não é preço em reais.** O resultado em BRL de um investidor
  brasileiro depende da variação do criptoativo e da taxa de câmbio
  USDT/BRL (ou USD/BRL), além de spreads de conversão.
- **Short não é padrão no spot.** Para lucrar com a queda seria necessário
  usar derivativos (futuros/perpétuos), empréstimo de ativos ou margem, com
  alavancagem, liquidação e risco de contraparte adicionais. No spot, a
  posição natural é comprada (long).

### Volatilidade

A volatilidade das criptomoedas é alta e pode ser ainda maior em ativos de
menor capitalização. Quedas rápidas de dois dígitos em poucas horas, *stops*
acionados em cascata, spreads largos e movimentos influenciados por
notícias/regulação são comuns. Volatilidade alta significa que a mesma posição
pode produzir ganhos ou perdas expressivos em curto prazo; não existe retorno
elevado sem risco elevado.

### Custódia

Há duas formas principais de guardar criptoativos:

- **Custódia em exchange (custodial):** a plataforma guarda os ativos em nome
  do cliente. Riscos de contraparte: falência ou congelamento de saques,
  invasão da plataforma, mudanças de regras e restrições regulatórias.
- **Autocustódia (self-custody):** o investidor controla a chave privada ou a
  *seed phrase* em carteira própria (inclusive carteiras de hardware). Quem
  perde a chave/seed perde o acesso ao ativo; não há recuperação. Riscos:
  golpes de phishing, malware, perda física do dispositivo, engenharia social
  e erros no registro da seed. A regra prática é "not your keys, not your
  coins" — quem não controla a chave depende de terceiros.

### Tributação

Operações com criptoativos **têm obrigações tributárias e de informação** no
Brasil. A Instrução Normativa RFB nº 1.888/2019 trata da prestação de
informações sobre operações com criptoativos e das regras de ganho de capital
aplicáveis. Limites, alíquotas e obrigações acessórias devem ser consultados
na Receita Federal e na legislação vigente; eles podem mudar e não são
detalhados neste material para evitar regras desatualizadas.

## Exemplo

Preços e taxas hipotéticos, apenas para ilustrar o cálculo. Um investidor
compra 0,02 BTC a USDT 50.000,00 por BTC, com taxa de negociação de 0,10%, e
depois vende tudo a USDT 55.000,00, com a mesma taxa.

1. **Compra:** 0,02 × 50.000,00 = USDT 1.000,00. Taxa: 0,10% × 1.000,00 =
   USDT 1,00. Desembolso total = **USDT 1.001,00**.
2. **Venda:** 0,02 × 55.000,00 = USDT 1.100,00. Taxa: 0,10% × 1.100,00 =
   USDT 1,10. Valor líquido = **USDT 1.098,90**.
3. **Resultado:** 1.098,90 − 1.001,00 = **USDT 97,90** de ganho.
4. **Retorno:** 97,90 / 1.001,00 = 0,09780 ≈ **9,78%**. O retorno apenas do
   preço foi 55.000 / 50.000 − 1 = 10,00%; a diferença vem das taxas.

**Efeito do câmbio:** suponha que o USDT valesse R$ 5,00 na compra e
R$ 5,20 na venda (hipotético). Investimento em reais = 1.001,00 × 5,00 =
R$ 5.005,00; valor líquido na venda = 1.098,90 × 5,20 = R$ 5.714,28; retorno
em BRL = 5.714,28 / 5.005,00 − 1 ≈ **14,17%**. Se o câmbio tivesse caído, o
retorno em reais seria menor — ou negativo — mesmo com o ativo em alta.

**Cenário de queda:** se a venda ocorresse a USDT 45.000,00, o valor líquido
seria 0,02 × 45.000 × (1 − 0,001) = USDT 899,10, prejuízo de USDT 101,90
(−10,18% sobre o desembolso), mostrando que a volatilidade corta nos dois
sentidos.

## Erros comuns

- **Achar que criptomoeda só sobe.** Movimentos de −50% ou mais já ocorreram
  em diversos ativos; use apenas capital cuja perda não comprometa sua vida
  financeira.
- **Confundir spot com derivativos.** Comprar no spot não é alavancado, mas
  não permite *short* por padrão; derivativos têm riscos de liquidação que
  não existem no spot.
- **Ignorar taxas, spread e slippage.** Taxas de negociação, spread e custos
  de saque/rede reduzem o resultado, sobretudo em operações frequentes.
- **Ignorar o câmbio.** Medir o resultado em USDT e comemorar um ganho que
  desaparece em BRL quando o real se valoriza.
- **Tratar USDT como risco zero.** Stablecoins têm risco de emissor,
  regulação e descolamento do par.
- **Descuidar da custódia.** Deixar tudo em exchange sem avaliar risco de
  contraparte, ou expor a seed phrase em sites, mensagens e golpes.
- **Esquecer obrigações fiscais.** Operações e ganhos podem exigir declaração
  e recolhimento conforme a legislação (IN RFB nº 1.888/2019 e normas
  vigentes); consulte a Receita Federal.
- **Operar em par errado.** Confundir BTC/USDT com BTC/BRL ou usar dados de
  uma exchange sem checar a moeda de cotação e a precisão do ativo.

## Exercícios

1. Compre 0,5 ETH a USDT 2.000,00 com taxa de 0,10% e venda a USDT 2.400,00
   com a mesma taxa. Calcule o ganho líquido e o retorno sobre o desembolso.
   **Resposta:** compra = 1.000,00 + 1,00 = 1.001,00; venda = 1.200,00 −
   1,20 = 1.198,80; ganho = 197,80; retorno = 197,80 / 1.001,00 ≈ **19,76%**.

2. Por que é possível comprar 0,01 BTC em uma exchange?
   **Resposta:** porque criptomoedas são divisíveis (1 BTC = 100.000.000
   satoshis) e o mercado spot aceita unidades fracionárias, respeitados os
   filtros de precisão e mínimo de cada exchange.

3. Cite um risco da custódia em exchange e um risco da autocustódia.
   **Resposta:** exchange: falência, congelamento de saques ou invasão da
   plataforma (risco de contraparte). Autocustódia: perda da chave privada ou
   da seed phrase (sem recuperação), phishing, malware ou golpes.

4. Um ativo sobe 10% em USDT, mas a cotação do USDT em reais cai de R$ 5,20
   para R$ 4,70. Qual é o retorno em reais?
   **Resposta:** (1 + 0,10) × (4,70 / 5,20) − 1 = 1,10 × 0,903846 − 1 ≈
   0,99423 − 1 = **−0,58%**. O ganho em dólar foi quase todo consumido pela
   queda do câmbio.

## Fontes

- Instrução Normativa RFB nº 1.888/2019 — Receita Federal:
  https://www.gov.br/receitafederal
- Receita Federal — criptoativos e ganhos de capital:
  https://www.gov.br/receitafederal
- Banco Central do Brasil — taxas de câmbio (PTAX): https://www.bcb.gov.br
- Binance Spot API — filtros de lote e precisão (documentação pública):
  https://binance-docs.github.io/apidocs/spot/en/

*Este conteúdo é educacional e não constitui recomendação de investimento. Rentabilidade passada não garante resultados futuros.*
