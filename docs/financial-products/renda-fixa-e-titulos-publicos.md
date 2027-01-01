---
title: Renda fixa e títulos públicos
category: financial-products
---

## Explicação

Em renda fixa, as regras de remuneração são conhecidas no momento da
aplicação: o investidor empresta dinheiro a um emissor (governo, banco ou
empresa) e recebe juros e/ou correção monetária. Ainda assim, renda fixa
**não significa risco zero**: existem risco de crédito do emissor, risco de
mercado (marcação a mercado), risco de liquidez e risco de inflação.

Os principais formatos de remuneração são:

- **Prefixado:** taxa de juros fixa acordada na compra, por exemplo 12% ao ano.
- **Pós-fixado:** rende um percentual de um índice, como 100% do CDI ou
  variação da taxa Selic.
- **Híbrido (IPCA+):** correção pela inflação (IPCA) mais uma taxa real fixa.

### Tesouro Direto

O Tesouro Direto é o programa de venda de títulos públicos federais a pessoas
físicas, intermediado por instituições financeiras e pela B3. Os títulos são
garantidos pelo Tesouro Nacional e **não contam com cobertura do FGC**.

- **Tesouro Selic (LFT):** pós-fixado que acompanha a taxa Selic, com
  deságio ou ágio no preço de compra. Tem baixa sensibilidade a variações de
  juros e é usado como referência de liquidez.
- **Tesouro Prefixado (LTN):** taxa fixa contratada; no vencimento paga o
  valor definido. O preço varia bastante com a taxa de juros de mercado.
- **Tesouro IPCA+ (NTN-B):** paga IPCA mais uma taxa real prefixada; algumas
  versões pagam cupons semestrais. É sensível tanto à inflação quanto aos
  juros reais e focaliza proteção contra a inflação.

O Tesouro Direto permite resgate antes do vencimento, mas nesse caso o preço
é o de mercado na data (sujeito à marcação a mercado). Também incidem a taxa
de custódia da B3 e a taxa da instituição financeira, cujos valores vigentes
devem ser consultados no site oficial.

### CDB, LCI e LCA

- **CDB (Certificado de Depósito Bancário):** o investidor empresta a um banco.
  Pode ser prefixado, pós-fixado (CDI) ou híbrido (IPCA+). Em regra, o IR é
  retido na fonte conforme tabela regressiva prevista na Lei nº 11.033/2004,
  art. 2º (alíquotas decrescentes conforme o prazo). A liquidez depende do
  contrato: há CDBs com liquidez diária e outros somente no vencimento.
- **LCI e LCA:** letras de crédito do setor imobiliário e do agronegócio,
  emitidas por instituições financeiras. Em regra, os rendimentos são isentos de imposto de renda
  para pessoa física (legislação específica: Lei nº 10.931/2004 para LCI e
  Lei nº 11.076/2005 para LCA); confirme sempre a regra vigente. Costumam ter
  carência ou prazo mínimo e rende menos em taxa bruta justamente pela
  isenção.

### FGC (Fundo Garantidor de Créditos)

CDB, LCI e LCA emitidos por instituições associadas contam com a cobertura do
FGC para depósitos elegíveis, **nos limites e condições vigentes definidos
pelo próprio FGC** (consulte https://www.fgc.org.br). Não presuma que
qualquer valor está coberto: antigos limites, tipos de investidor e
instrumentos variam, e Tesouro Direto está fora da cobertura do FGC. A
proteção é contra a falência da instituição emissora, não contra a marcação a
mercado.

### Marcação a mercado e liquidez

Títulos prefixados e IPCA+ têm preço que oscila com a taxa de juros de
mercado: quando os juros **sobem**, o preço dos títulos já emitidos **cai**;
quando os juros caem, o preço sobe. Quem mantém até o vencimento recebe o
fluxo contratado (salvo risco de crédito), mas quem vende antes pode receber
menos do que investiu. O Tesouro Selic e CDBs pós-fixados têm menor
sensibilidade. Liquidez é a facilidade de resgatar: prazos de carência,
janelas de resgate e ausência de mercado secundário podem limitar a saída.

## Exemplo

Considere valores hipotéticos, capitalização anual e nenhum imposto ou taxa,
para isolar o efeito das taxas de juros. Um investidor aplica R$ 10.000,00 por
2 anos.

**1. Tesouro Prefixado a 12% ao ano:**

```
Valor final = 10.000,00 × (1 + 0,12)² = 10.000,00 × 1,2544 = R$ 12.544,00
```

**2. CDB a 100% do CDI, com CDI médio de 10% ao ano no período:**

```
Valor final = 10.000,00 × (1 + 0,10)² = 10.000,00 × 1,21 = R$ 12.100,00
```

O prefixado rendeu mais (12.544,00 > 12.100,00) porque 12% > 10%.

**3. CDB a 110% do CDI:** a taxa efetiva aproximada é 1,10 × 10% = 11% ao ano
(a convenção de mercado aproxima a taxa; o cálculo financeiro exato pode ter
pequenas diferenças de capitalização):

```
Valor final ≈ 10.000,00 × (1 + 0,11)² = 10.000,00 × 1,2321 = R$ 12.321,00
```

Ainda assim o prefixado de 12% ganha. O **ponto de equilíbrio** é o CDI que
iguala 110% do CDI a 12% ao ano: `12% / 1,10 = 10,909% ao ano`. Se o CDI
subir acima disso, o CDB de 110% passa a ganhar; se ficar abaixo, o prefixado
ganha.

**4. Marcação a mercado:** suponha que, após 1 ano, o investidor do prefixado
precise vender o título antecipadamente, faltando 1 ano para o vencimento, e a
taxa de mercado para 1 ano tenha subido de 12% para 14% ao ano. O valor de
venda aproximado é o valor que será recebido no vencimento descontado pela
nova taxa:

```
Valor de venda = 12.544,00 / 1,14 = R$ 11.003,51
Retorno acumulado = 11.003,51 / 10.000,00 − 1 = 10,04% em 1 ano
```

O retorno caiu de 12% para 10,04% ao ano por causa da alta dos juros, embora
ainda seja positivo. Se a taxa tivesse caído para 10% ao ano, o valor de venda
seria 12.544,00 / 1,10 = R$ 11.403,64 (+14,04%).

## Erros comuns

- **Achar que renda fixa não tem risco.** Há risco de crédito, de liquidez,
  de mercado (marcação) e de inflação; a cobertura do FGC tem limites e
  condições.
- **Confundir taxa contratada com retorno garantido na venda antecipada.**
  O 12% só é recebido integralmente se o título for carregado até o vencimento
  e o emissor honrar o pagamento.
- **Ignorar a marcação a mercado.** Títulos prefixados e IPCA+ podem valer
  menos que o investido quando os juros sobem.
- **Comparar taxas brutas sem ajustar imposto.** Um CDB bruto de 12% pode
  render menos líquido que uma LCI isenta de taxa menor; considere IR e
  taxas de custódia.
- **Achar que o FGC cobre qualquer valor e qualquer produto.** Limites e
  condições vigentes estão no site do FGC; Tesouro Direto não é coberto.
- **Esquecer a inflação.** Um prefixado de 8% ao ano com inflação de 6% rende
  apenas cerca de 1,89% real: (1,08 / 1,06) − 1 = 0,0189.
- **Assumir liquidez diária.** LCI/LCA e alguns CDBs têm carência; resgatar
  antes pode não ser possível ou pode ter perda.
- **Ignorar taxas.** Custódia B3, taxa da corretora e impostos reduzem o
  resultado; consulte os valores e regras vigentes.

## Exercícios

1. Aplique R$ 5.000,00 a 10% ao ano (capitalização anual) por 2 anos.
   **Resposta:** 5.000,00 × 1,10² = 5.000,00 × 1,21 = **R$ 6.050,00**; ganho
   de R$ 1.050,00.

2. Com CDI de 9% ao ano, quanto rende aproximadamente R$ 1.000,00 em 1 ano
   em um CDB de 120% do CDI?
   **Resposta:** taxa aproximada = 1,20 × 9% = 10,8% ao ano; valor ≈
   1.000,00 × 1,108 = **R$ 1.108,00** (sem considerar impostos).

3. Um prefixado de 10% ao ano foi comprado por R$ 10.000,00 para 2 anos. Após
   1 ano, a taxa de mercado para 1 ano sobe para 12% ao ano. Qual o valor
   aproximado de venda e o retorno acumulado?
   **Resposta:** valor no vencimento = 10.000 × 1,10² = 12.100,00; venda =
   12.100,00 / 1,12 = **R$ 10.803,57**; retorno = 10.803,57 / 10.000,00 − 1 =
   **8,04%**.

4. O Tesouro Direto é coberto pelo FGC? E um CDB?
   **Resposta:** o Tesouro Direto tem garantia do Tesouro Nacional e não é
   coberto pelo FGC. CDBs de instituições associadas podem ser cobertos pelo
   FGC para depósitos elegíveis, nos limites e condições vigentes
   (fgc.org.br).

5. Explique a diferença entre Tesouro Selic e Tesouro Prefixado em relação à
   marcação a mercado.
   **Resposta:** o Tesouro Selic é pós-fixado e acompanha a Selic, com baixa
   sensibilidade a mudanças de juros; o Tesouro Prefixado tem taxa fixa e seu
   preço cai quando os juros de mercado sobem, podendo gerar perda em venda
   antecipada.

## Fontes

- Tesouro Direto — títulos, taxas e regras: https://www.tesourodireto.com.br
- B3 — Tesouro Direto e taxas de custódia: https://www.b3.com.br
- FGC — cobertura e limites vigentes: https://www.fgc.org.br
- Lei nº 11.033/2004 (tributação de aplicações financeiras) — Planalto:
  https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l11033.htm
- Lei nº 10.931/2004 (LCI) — Planalto:
  https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l10.931.htm
- Lei nº 11.076/2005 (LCA) — Planalto:
  https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11076.htm
- Banco Central do Brasil — Selic e CDI: https://www.bcb.gov.br
- IBGE — IPCA: https://www.ibge.gov.br

*Este conteúdo é educacional e não constitui recomendação de investimento. Rentabilidade passada não garante resultados futuros.*
