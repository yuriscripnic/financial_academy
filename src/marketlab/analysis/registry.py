"""Documentation registry for the technical indicators.

Each entry describes one indicator in Brazilian Portuguese: a human-readable
title, the exact formula with parameters and units, the calculation
limitations (warm-up, approximation, session assumptions) and the meaning of
each parameter. This registry is the single source of truth for educational
notes and UI labels; it does not compute anything.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict


class IndicatorInfo(BaseModel):
    """Descriptive metadata for a technical indicator."""

    model_config = ConfigDict(frozen=True)

    name: str
    title_pt: str
    formula: str
    limitations: str
    params: dict[str, str]


INDICATORS: dict[str, IndicatorInfo] = {
    "sma": IndicatorInfo(
        name="sma",
        title_pt="Média Móvel Simples (SMA)",
        formula=(
            "SMA_t = (1/N) × Σ_{i=0}^{N-1} P_{t-i}, onde P é o preço de fechamento "
            "e N = period (número de barras); unidade: mesma do preço."
        ),
        limitations=(
            "Requer ao menos N barras; as N-1 primeiras barras ficam vazias (NaN). "
            "Reage com atraso e sofre efeito de borda (a saída de uma barra antiga "
            "pode mudar o valor). Média aritmética simples, sem pesos; é aproximação "
            "em ponto flutuante e não constitui sinal de compra ou venda."
        ),
        params={
            "close": "Série de preços de fechamento (float).",
            "period": "Número de barras da janela (inteiro >= 1).",
        },
    ),
    "ema": IndicatorInfo(
        name="ema",
        title_pt="Média Móvel Exponencial (EMA)",
        formula=(
            "EMA_t = α × P_t + (1 - α) × EMA_{t-1}, com α = 2 / (N + 1), "
            "N = period (barras) e EMA_0 = P_0 (semente no primeiro valor); "
            "unidade: mesma do preço."
        ),
        limitations=(
            "A semente é o primeiro preço, portanto não há barras vazias e os "
            "primeiros valores dependem do início da série, diferindo de "
            "implementações que usam SMA como semente. Suavização exponencial "
            "com aproximação em ponto flutuante; reage com atraso ao preço."
        ),
        params={
            "close": "Série de preços de fechamento (float).",
            "period": "Número de barras do span (inteiro >= 1; α = 2/(N+1)).",
        },
    ),
    "rsi": IndicatorInfo(
        name="rsi",
        title_pt="Índice de Força Relativa (RSI)",
        formula=(
            "RSI_t = 100 - 100 / (1 + RS_t), RS_t = GA_t / PA_t; "
            "GA_t = [(N-1)×GA_{t-1} + max(Δ_t, 0)] / N e "
            "PA_t = [(N-1)×PA_{t-1} + max(-Δ_t, 0)] / N (suavização de Wilder), "
            "Δ_t = P_t - P_{t-1}; semente em t=N com médias simples de Δ_1..Δ_N; "
            "unidade: índice adimensional de 0 a 100."
        ),
        limitations=(
            "As N primeiras barras ficam vazias; o primeiro valor surge no índice N. "
            "Se PA = 0, o RSI é 100 quando GA > 0 e 50 quando ambos são zero. "
            "A suavização de Wilder (α = 1/N) difere do RSI de média simples e "
            "períodos curtos geram mais ruído. Aproximação em ponto flutuante."
        ),
        params={
            "close": "Série de preços de fechamento (float).",
            "period": "Número de barras do lookback (inteiro >= 1; padrão 14).",
        },
    ),
    "macd": IndicatorInfo(
        name="macd",
        title_pt="MACD (Moving Average Convergence Divergence)",
        formula=(
            "MACD_t = EMA(P_t, fast) - EMA(P_t, slow); "
            "sinal_t = EMA(MACD_t, signal); histograma_t = MACD_t - sinal_t, "
            "com spans em barras (padrão fast=12, slow=26, signal=9); "
            "unidade: mesma do preço."
        ),
        limitations=(
            "Todas as EMAs usam adjust=False com semente no primeiro valor, logo "
            "não há barras vazias e os primeiros valores diferem de bibliotecas "
            "que fazem warm-up com SMA. Exige fast < slow. O sinal é defasado em "
            "relação ao preço e o cálculo é aproximação em ponto flutuante."
        ),
        params={
            "close": "Série de preços de fechamento (float).",
            "fast": "Span da EMA rápida em barras (inteiro >= 1, menor que slow; padrão 12).",
            "slow": "Span da EMA lenta em barras (inteiro >= 1, maior que fast; padrão 26).",
            "signal": "Span da EMA da linha MACD em barras (inteiro >= 1; padrão 9).",
        },
    ),
    "bollinger": IndicatorInfo(
        name="bollinger",
        title_pt="Bandas de Bollinger",
        formula=(
            "MB_t = SMA(P_t, period); σ_t = desvio-padrão populacional de P em "
            "period barras (ddof=0); banda superior = MB_t + num_std × σ_t; "
            "banda inferior = MB_t - num_std × σ_t; unidade: mesma do preço."
        ),
        limitations=(
            "As period-1 primeiras barras ficam vazias. Usa desvio-padrão "
            "populacional (ddof=0), diferente de ddof=1. As bandas se alargam com "
            "a volatilidade e preços fora das bandas não são automaticamente sinal "
            "de compra ou venda. Aproximação em ponto flutuante."
        ),
        params={
            "close": "Série de preços de fechamento (float).",
            "period": "Número de barras da janela (inteiro >= 1; padrão 20).",
            "num_std": "Número de desvios-padrão das bandas (float > 0; padrão 2.0).",
        },
    ),
    "atr": IndicatorInfo(
        name="atr",
        title_pt="Average True Range (ATR)",
        formula=(
            "TR_t = max(H_t - L_t, |H_t - C_{t-1}|, |L_t - C_{t-1}|) para t >= 1 "
            "(TR_0 = NaN); ATR_N = média de TR_1..TR_N; "
            "ATR_t = [(N-1)×ATR_{t-1} + TR_t] / N; unidade: mesma do preço."
        ),
        limitations=(
            "A barra inicial é excluída, pois o true range precisa do fechamento "
            "anterior; o primeiro ATR válido está no índice N e são necessárias "
            "N+1 barras. Mede volatilidade, não direção. Aproximação em ponto "
            "flutuante."
        ),
        params={
            "high": "Série de máximas (float).",
            "low": "Série de mínimas (float).",
            "close": "Série de fechamentos (float).",
            "period": "Número de barras da suavização de Wilder (inteiro >= 1; padrão 14).",
        },
    ),
    "obv": IndicatorInfo(
        name="obv",
        title_pt="On-Balance Volume (OBV)",
        formula=(
            "OBV_0 = 0; OBV_t = OBV_{t-1} + V_t se C_t > C_{t-1}; "
            "OBV_{t-1} - V_t se C_t < C_{t-1}; OBV_{t-1} se C_t = C_{t-1}; "
            "unidade: volume acumulado (mesma unidade de volume)."
        ),
        limitations=(
            "Começa em zero e não possui warm-up. O valor absoluto depende do "
            "histórico incluído e do volume disponível; barras sem variação de "
            "preço não alteram o OBV. Volumes fornecidos por provedores podem ser "
            "aproximados ou ausentes em certos mercados. Aproximação em ponto "
            "flutuante."
        ),
        params={
            "close": "Série de preços de fechamento (float).",
            "volume": "Série de volumes por barra (float, mesma unidade do ativo).",
        },
    ),
    "vwap": IndicatorInfo(
        name="vwap",
        title_pt="VWAP (Preço Médio Ponderado por Volume)",
        formula=(
            "TP_t = (H_t + L_t + C_t) / 3; "
            "VWAP_t = Σ(TP_i × V_i) / Σ V_i dentro da sessão "
            "(somas acumuladas desde o início do grupo/sessão); unidade: preço."
        ),
        limitations=(
            "Depende da definição de sessão: sem sessions, acumula desde a primeira "
            "barra de toda a série, o que só é válido para uma única sessão. As "
            "sessões devem estar alinhadas ao índice dos preços. O preço típico "
            "(H+L+C)/3 aproxima o preço médio intradiário; volume acumulado zero "
            "produz NaN e volume não confiável invalida a leitura. Aproximação em "
            "ponto flutuante."
        ),
        params={
            "high": "Série de máximas (float).",
            "low": "Série de mínimas (float).",
            "close": "Série de fechamentos (float).",
            "volume": "Série de volumes por barra (float, mesma unidade do ativo).",
            "sessions": "Série opcional com identificador da sessão por barra; "
            "quando ausente, todas as barras formam um único grupo.",
        },
    ),
}
