---
title: "Fixed Income and Government Bonds (Renda Fixa e Títulos Públicos)"
category: financial-products
---

## Explanation

In fixed income (renda fixa), the remuneration rules are known at the time of
the investment: the investor lends money to an issuer (government, bank or
company) and receives interest and/or inflation adjustment. Even so, fixed
income **does not mean zero risk**: there is issuer credit risk, market risk
(mark-to-market — marcação a mercado), liquidity risk and inflation risk.

The main remuneration formats are:

- **Fixed-rate (prefixado):** a fixed interest rate agreed at purchase, for
  example 12% per year.
- **Floating-rate (pós-fixado):** earns a percentage of an index, such as
  100% of CDI (Certificado de Depósito Interbancário) or the variation of the
  Selic rate.
- **Hybrid (IPCA+):** inflation adjustment (IPCA) plus a fixed real rate.

### Treasury Direct (Tesouro Direto)

Tesouro Direto is the program for selling federal government bonds (títulos
públicos) to individuals, intermediated by financial institutions and B3. The
bonds are guaranteed by the National Treasury and **are not covered by the FGC
(Fundo Garantidor de Créditos)**.

- **Tesouro Selic (LFT):** floating-rate bond that tracks the Selic rate, with
  a discount or premium on the purchase price. It has low sensitivity to
  interest-rate changes and is used as a liquidity benchmark.
- **Tesouro Prefixado (LTN):** fixed contracted rate; at maturity it pays the
  defined amount. Its price varies considerably with the market interest
  rate.
- **Tesouro IPCA+ (NTN-B):** pays IPCA plus a fixed real rate; some versions
  pay semiannual coupons. It is sensitive to both inflation and real interest
  rates and focuses on inflation protection.

Tesouro Direto allows early redemption, but in that case the price is the
market price on the date (subject to mark-to-market). There is also the B3
custody fee and the financial institution's fee, whose current amounts must be
checked on the official website.

### CDB, LCI and LCA

- **CDB (Certificado de Depósito Bancário):** the investor lends to a bank. It
  can be fixed-rate, floating-rate (CDI) or hybrid (IPCA+). As a rule, income
  tax (Imposto de Renda) is withheld at source according to the regressive
  table in Lei nº 11.033/2004, art. 2º (rates decreasing with the term).
  Liquidity depends on the contract: some CDBs have daily liquidity and others
  only at maturity.
- **LCI and LCA:** real estate and agribusiness credit letters issued by
  financial institutions. As a rule, the yields are exempt from income tax for
  individuals (specific legislation: Lei nº 10.931/2004 for LCI and Lei
  nº 11.076/2005 for LCA); always confirm the rule in force. They usually have
  a grace period or minimum term and pay a lower gross rate precisely because
  of the exemption.

### FGC (Fundo Garantidor de Créditos)

CDBs, LCIs and LCAs issued by associated institutions are covered by the FGC
for eligible deposits, **within the limits and conditions in force defined by
the FGC itself** (see https://www.fgc.org.br). Do not assume that any amount
is covered: historical limits, investor types and instruments vary, and
Tesouro Direto is outside FGC coverage. The protection is against the failure
of the issuing institution, not against mark-to-market.

### Mark-to-market and liquidity

Fixed-rate and IPCA+ bonds have prices that fluctuate with the market interest
rate: when rates **rise**, the price of bonds already issued **falls**; when
rates fall, the price rises. Whoever holds to maturity receives the contracted
cash flow (barring credit risk), but whoever sells early may receive less than
invested. Tesouro Selic and floating-rate CDBs have lower sensitivity.
Liquidity is the ease of redeeming: grace periods, redemption windows and the
absence of a secondary market can limit the exit.

## Example

Consider hypothetical values, annual compounding and no taxes or fees, to
isolate the effect of interest rates. An investor invests R$ 10,000.00 for
2 years. For annual compounding, the future value is:

$$
V = P \times (1 + i)^n
$$

where $P$ is the principal, $i$ the annual rate and $n$ the number of years.

**1. Tesouro Prefixado at 12% per year:**

$$
V = 10{,}000.00 \times (1 + 0.12)^2 = 10{,}000.00 \times 1.2544 = \mathbf{R\$\ 12{,}544.00}
$$

**2. CDB at 100% of CDI, with an average CDI of 10% per year over the period:**

$$
V = 10{,}000.00 \times (1 + 0.10)^2 = 10{,}000.00 \times 1.21 = \mathbf{R\$\ 12{,}100.00}
$$

The fixed-rate bond earned more (12,544.00 > 12,100.00) because 12% > 10%.

**3. CDB at 110% of CDI:** the approximate effective rate is
$1.10 \times 10\% = 11\%$ per year (market convention approximates the rate;
the exact financial calculation may have small compounding differences):

$$
V \approx 10{,}000.00 \times (1 + 0.11)^2 = 10{,}000.00 \times 1.2321 = \mathbf{R\$\ 12{,}321.00}
$$

The 12% fixed-rate bond still wins. The **break-even point** is the CDI that
makes 110% of CDI equal to 12% per year: $12\% / 1.10 = 10.909\%$ per year.
If CDI rises above that, the 110% CDB starts to win; if it stays below, the
fixed-rate bond wins.

For a floating-rate CDB paying a percentage $p$ of CDI, the approximate
effective annual rate is:

$$
i_{\text{CDB}} \approx \frac{p}{100} \times \text{CDI}
$$

**4. Mark-to-market:** suppose that, after 1 year, the fixed-rate bond
investor needs to sell the bond early with 1 year left to maturity, and the
market rate for 1 year has risen from 12% to 14% per year. The approximate
sale value is the amount to be received at maturity discounted at the new
rate:

$$
V_{\text{sale}} = \frac{12{,}544.00}{1.14} = \mathbf{R\$\ 11{,}003.51}
$$

$$
R_{\text{cumulative}} = \frac{11{,}003.51}{10{,}000.00} - 1 = \mathbf{10.04\%} \text{ in 1 year}
$$

The return fell from 12% to 10.04% per year because of the rate increase, even
though it is still positive. If the rate had fallen to 10% per year, the sale
value would be $12{,}544.00 / 1.10 = \text{R\$ } 11{,}403.64$ (+14.04%).

The chart below uses illustrative, hypothetical values — not real market data
— comparing simple and compound growth at 12% per year.

```marketlab-chart
compound_interest_example
```

## Common mistakes

- **Thinking fixed income has no risk.** There is credit risk, liquidity risk,
  market (mark-to-market) risk and inflation risk; FGC coverage has limits and
  conditions.
- **Confusing the contracted rate with a guaranteed return on early sale.**
  The 12% is only fully received if the bond is held to maturity and the
  issuer honors payment.
- **Ignoring mark-to-market.** Fixed-rate and IPCA+ bonds can be worth less
  than invested when rates rise.
- **Comparing gross rates without adjusting for tax.** A gross CDB at 12% may
  yield less net than an exempt LCI at a lower rate; consider income tax and
  custody fees.
- **Thinking the FGC covers any amount and any product.** Current limits and
  conditions are on the FGC website; Tesouro Direto is not covered.
- **Forgetting inflation.** A fixed-rate bond at 8% per year with 6% inflation
  yields only about 1.89% real: $(1.08 / 1.06) - 1 = 0.0189$.
- **Assuming daily liquidity.** LCIs/LCAs and some CDBs have grace periods;
  redeeming early may not be possible or may involve a loss.
- **Ignoring fees.** B3 custody, brokerage fee and taxes reduce the result;
  check the current amounts and rules.

## Exercises

1. Invest R$ 5,000.00 at 10% per year (annual compounding) for 2 years.
   **Answer:** $5000.00 \times 1.10^2 = 5000.00 \times 1.21 =
   \mathbf{R\$\ 6{,}050.00}$; gain of R$ 1,050.00.

2. With CDI at 9% per year, how much does R$ 1,000.00 earn in approximately
   1 year in a CDB at 120% of CDI?
   **Answer:** approximate rate = $1.20 \times 9\% = 10.8\%$ per year; value
   $\approx 1000.00 \times 1.108 = \mathbf{R\$\ 1{,}108.00}$ (before taxes).

3. A fixed-rate bond at 10% per year was bought for R$ 10,000.00 for 2 years.
   After 1 year, the market rate for 1 year rises to 12% per year. What is the
   approximate sale value and the cumulative return?
   **Answer:** value at maturity = $10{,}000 \times 1.10^2 = 12{,}100.00$;
   sale = $12{,}100.00 / 1.12 = \mathbf{R\$\ 10{,}803.57}$; return =
   $10{,}803.57 / 10{,}000.00 - 1 = \mathbf{8.04\%}$.

4. Is Tesouro Direto covered by the FGC? And a CDB?
   **Answer:** Tesouro Direto has a National Treasury guarantee and is not
   covered by the FGC. CDBs from associated institutions may be covered by the
   FGC for eligible deposits, within the limits and conditions in force
   (fgc.org.br).

5. Explain the difference between Tesouro Selic and Tesouro Prefixado
   regarding mark-to-market.
   **Answer:** Tesouro Selic is floating-rate and tracks the Selic rate, with
   low sensitivity to rate changes; Tesouro Prefixado has a fixed rate and its
   price falls when market rates rise, which can cause a loss on early sale.

## Sources

- Tesouro Direto — bonds, fees and rules: https://www.tesourodireto.com.br
- B3 — Tesouro Direto and custody fees: https://www.b3.com.br
- FGC — coverage and current limits: https://www.fgc.org.br
- Lei nº 11.033/2004 (taxation of financial investments) — Planalto:
  https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l11033.htm
- Lei nº 10.931/2004 (LCI) — Planalto:
  https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2004/lei/l10.931.htm
- Lei nº 11.076/2005 (LCA) — Planalto:
  https://www.planalto.gov.br/ccivil_03/_ato2004-2006/2005/lei/l11076.htm
- Banco Central do Brasil — Selic and CDI: https://www.bcb.gov.br
- IBGE — IPCA: https://www.ibge.gov.br

*This content is educational and is not investment advice (não constitui recomendação de investimento). Past performance does not guarantee future results.*
