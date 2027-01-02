---
title: "Cryptocurrencies (Criptomoedas)"
category: financial-products
---

## Explanation

Cryptocurrencies (criptomoedas) are digital assets transferred and recorded on
*blockchain* networks, without a mandatory central authority. In this course
the focus is the **spot** market: the investor buys and holds the asset unit
(for example, BTC), without leverage and without margin obligations.

### Spot market, 24 hours a day, 7 days a week

The cryptocurrency market operates **24/7** on global exchanges: there is no
closing time or single session as on B3. This brings advantages (liquidity at
any hour) and risks: prices can move overnight and on weekends, when you are
not monitoring them, and liquidity varies throughout the day and across pairs.
The market also lacks circuit-breaker mechanisms equivalent to those of
traditional exchanges.

### Fractional units and quote currency

Cryptocurrencies are divisible into very small fractions: 1 BTC equals
100,000,000 satoshis, and exchanges allow buying fractions (for example,
0.001 BTC), respecting the precision and minimum sizes defined by each
platform (lot and minimum-notional filters). The price is quoted in a **quote
currency** (moeda de cotação): pairs such as BTC/USDT or BTC/BRL. Pay
attention:

- **USDT is not guaranteed money.** It is a *stablecoin* that seeks parity
  with the US dollar, but it can depeg and carries issuer risk.
- **A price in USDT is not a price in reais.** The BRL result of a Brazilian
  investor depends on the crypto asset's movement and on the USDT/BRL (or
  USD/BRL) exchange rate, plus conversion spreads.
- **Shorting is not standard in spot.** To profit from a decline one would
  need derivatives (futures/perpetuals), asset borrowing or margin, with
  additional leverage, liquidation and counterparty risk. In spot, the natural
  position is long (comprada).

### Volatility

Cryptocurrency volatility is high and can be even higher in smaller-cap assets.
Fast double-digit drops within a few hours, cascading *stops*, wide spreads
and moves driven by news/regulation are common. High volatility means the same
position can produce large gains or losses in a short period; there is no high
return without high risk.

### Custody (custódia)

There are two main ways to store crypto assets:

- **Exchange custody (custodial):** the platform holds the assets on behalf of
  the client. Counterparty risks: bankruptcy or withdrawal freezes, platform
  hacking, rule changes and regulatory restrictions.
- **Self-custody (autocustódia):** the investor controls the private key or
  the *seed phrase* in their own wallet (including hardware wallets). Whoever
  loses the key/seed loses access to the asset; there is no recovery. Risks:
  phishing scams, malware, physical loss of the device, social engineering and
  errors when recording the seed. The rule of thumb is "not your keys, not
  your coins" — whoever does not control the key depends on third parties.

### Taxation

Transactions with crypto assets **have tax and reporting obligations** in
Brazil. Instrução Normativa RFB nº 1.888/2019 addresses the reporting of
crypto asset transactions and the applicable capital gain rules. Thresholds,
rates and ancillary obligations must be checked with the Receita Federal and
under the legislation in force; they can change and are not detailed in this
material in order to avoid outdated rules.

## Example

Hypothetical prices and fees, only to illustrate the calculation. An investor
buys 0.02 BTC at USDT 50,000.00 per BTC, with a trading fee of 0.10%, and then
sells everything at USDT 55,000.00, with the same fee.

1. **Purchase:** $0.02 \times 50{,}000.00 = \text{USDT } 1{,}000.00$. Fee:
   $0.10\% \times 1{,}000.00 = \text{USDT } 1.00$. Total outlay:
   $\mathbf{\text{USDT } 1{,}001.00}$.
2. **Sale:** $0.02 \times 55{,}000.00 = \text{USDT } 1{,}100.00$. Fee:
   $0.10\% \times 1{,}100.00 = \text{USDT } 1.10$. Net value:
   $\mathbf{\text{USDT } 1{,}098.90}$.
3. **Result:** $1098.90 - 1001.00 = \mathbf{\text{USDT } 97.90}$ gain.
4. **Return:** $97.90 / 1001.00 = 0.09780 \approx \mathbf{9.78\%}$. The
   price-only return was $55{,}000 / 50{,}000 - 1 = 10.00\%$; the difference
   comes from the fees.

**Exchange-rate effect:** suppose USDT was worth R$ 5.00 at purchase and
R$ 5.20 at sale (hypothetical). Investment in reais =
$\text{USDT } 1001.00 \times 5.00 = \text{R\$ } 5005.00$; net sale value =
$\text{USDT } 1098.90 \times 5.20 = \text{R\$ } 5714.28$; BRL return:

$$
R_{\text{BRL}} = \frac{5714.28}{5005.00} - 1 \approx \mathbf{14.17\%}
$$

Equivalently, the BRL return combines the USDT return and the exchange-rate
change:

$$
R_{\text{BRL}} = (1 + R_{\text{USDT}}) \times \frac{\text{FX}_{\text{sell}}}{\text{FX}_{\text{buy}}} - 1
$$

If the exchange rate had fallen, the return in reais would be smaller — or
negative — even with the asset rising.

**Decline scenario:** if the sale occurred at USDT 45,000.00, the net value
would be $0.02 \times 45{,}000 \times (1 - 0.001) = \text{USDT } 899.10$, a
loss of USDT 101.90 (−10.18% on the outlay), showing that volatility cuts both
ways.

## Common mistakes

- **Thinking crypto only goes up.** Moves of −50% or more have already
  occurred in several assets; use only capital whose loss does not compromise
  your financial life.
- **Confusing spot with derivatives.** Buying spot is not leveraged, but it
  does not allow *shorting* by default; derivatives carry liquidation risks
  that do not exist in spot.
- **Ignoring fees, spread and slippage.** Trading fees, spread and
  withdrawal/redemption costs reduce the result, especially in frequent
  trading.
- **Ignoring the exchange rate.** Measuring the result in USDT and
  celebrating a gain that disappears in BRL when the real strengthens.
- **Treating USDT as zero risk.** Stablecoins carry issuer, regulatory and
  depeg risk.
- **Neglecting custody.** Leaving everything on an exchange without assessing
  counterparty risk, or exposing the seed phrase on websites, messages and
  scams.
- **Forgetting tax obligations.** Transactions and gains may require
  reporting and payment under the legislation (IN RFB nº 1.888/2019 and rules
  in force); consult the Receita Federal.
- **Trading the wrong pair.** Confusing BTC/USDT with BTC/BRL or using data
  from an exchange without checking the quote currency and asset precision.

## Exercises

1. Buy 0.5 ETH at USDT 2,000.00 with a 0.10% fee and sell at USDT 2,400.00
   with the same fee. Calculate the net gain and the return on the outlay.
   **Answer:** purchase = $1000.00 + 1.00 = 1001.00$; sale =
   $1200.00 - 1.20 = 1198.80$; gain = $197.80$; return =
   $197.80 / 1001.00 \approx \mathbf{19.76\%}$.

2. Why is it possible to buy 0.01 BTC on an exchange?
   **Answer:** because cryptocurrencies are divisible (1 BTC = 100,000,000
   satoshis) and the spot market accepts fractional units, subject to each
   exchange's precision and minimum filters.

3. Give one risk of exchange custody and one risk of self-custody.
   **Answer:** exchange: bankruptcy, withdrawal freeze or platform hacking
   (counterparty risk). Self-custody: loss of the private key or seed phrase
   (no recovery), phishing, malware or scams.

4. An asset rises 10% in USDT, but the USDT price in reais falls from
   R$ 5.20 to R$ 4.70. What is the return in reais?
   **Answer:** $(1 + 0.10) \times (4.70 / 5.20) - 1 = 1.10 \times 0.903846 - 1
   \approx 0.99423 - 1 = \mathbf{-0.58\%}$. The dollar gain was almost
   entirely consumed by the exchange-rate decline.

## Sources

- Instrução Normativa RFB nº 1.888/2019 — Receita Federal:
  https://www.gov.br/receitafederal
- Receita Federal — crypto assets and capital gains:
  https://www.gov.br/receitafederal
- Banco Central do Brasil — exchange rates (PTAX): https://www.bcb.gov.br
- Binance Spot API — lot and precision filters (public documentation):
  https://binance-docs.github.io/apidocs/spot/en/

*This content is educational and is not investment advice (não constitui recomendação de investimento). Past performance does not guarantee future results.*
