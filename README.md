# Financial Market Lab

Plataforma educacional de pesquisa de investimentos, análise técnica,
_backtesting_ e _paper trading_ com foco no investidor brasileiro (B3), mas
com suporte multi-mercado: B3, EUA, Europa, Ásia e criptomoedas. Todo o
cálculo financeiro é determinístico e os dados de mercado são reais e
rastreáveis até sua fonte.

> **Nenhuma ordem real é executada.** O projeto não contém execução em
> corretora, roteamento de ordens nem integração de negociação real. Todo o
> conteúdo tem finalidade educacional e de pesquisa e **não constitui
> recomendação de investimento**. Desempenho passado não garante resultados
> futuros.

## O que é

O Financial Market Lab permite:

- consultar séries históricas OHLCV reais de ações, ETFs, BDRs, FIIs,
  índices e criptomoedas, com indicadores técnicos, proveniência e relatório
  de qualidade dos dados;
- simular um **Estudo de Caso** de aporte único com retorno total (splits,
  dividendos em caixa, custos explícitos, câmbio e benchmark CDI opcional);
- desenvolver estratégias, rodar **backtests** event-driven com custos e risco
  explícitos, comparar com CDI e revisar a robustez (divisão 70/30 e
  sensibilidade a parâmetros);
- operar **paper trading** persistente com contas virtuais, ordens manuais e
  avaliação de estratégias sobre cotações/dados reais;
- usar um **mentor educacional**: diagnóstico determinístico sempre
  disponível e, opcionalmente, uma camada de LLM (Anthropic) fundamentada
  apenas nos resultados determinísticos;
- estudar material didático em português na página **Aprender**.

## Requisitos e instalação

Requisitos: Python 3.12+ e acesso à internet apenas para buscar dados reais
(consultas aos provedores). A suíte de testes não usa a rede.

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

Opcional — mentor com LLM. O modo determinístico funciona sem chave e sem
nenhum pacote extra. O provedor padrão é o **OpenCode Go** (API compatível com
OpenAI, via `httpx`, sem dependência extra): basta ter `OPENCODE_API_KEY` no
ambiente (ou `MARKETLAB_OPENCODE_API_KEY` / `.env`). O modelo padrão é
`deepseek-v4.1-flash` — melhor custo-benefício para a mentoria financeira no
momento (raciocínio forte, contexto de 1M tokens, US$ 0,15/1M entrada e
US$ 0,60/1M saída), ajustável por `MARKETLAB_OPENCODE_MODEL`.

Alternativa opcional — Anthropic (requer o extra `.[llm]`; usada apenas quando
não há chave OpenCode Go):

```bash
pip install -e ".[llm]"
# depois defina MARKETLAB_ANTHROPIC_API_KEY no seu .env
```

Variáveis de ambiente (lidas do ambiente ou de `.env`; valores vazios usam os
padrões de `src/marketlab/config.py`):

| Variável | Padrão | Função |
| --- | --- | --- |
| `MARKETLAB_REPORTING_CURRENCY` | `BRL` | Moeda de relatório dos estudos de caso. |
| `MARKETLAB_DATA_DIR` | `data` | Diretório raiz do cache Parquet de barras. |
| `MARKETLAB_DATABASE_URL` | `sqlite:///./marketlab.db` | Banco SQLAlchemy para paper trading e mentor (SQLite local ou PostgreSQL). |
| `OPENCODE_API_KEY` (ou `MARKETLAB_OPENCODE_API_KEY`) | vazio | Chave do OpenCode Go (plano Go) para o mentor com LLM; vazia = modo determinístico sem OpenCode Go. |
| `MARKETLAB_OPENCODE_MODEL` | `deepseek-v4.1-flash` | Modelo OpenCode Go usado pelo mentor com LLM. |
| `MARKETLAB_OPENCODE_BASE_URL` | `https://opencode.ai/inference/go/openai/v1` | Base URL compatível com OpenAI do OpenCode Go. |
| `MARKETLAB_OPENCODE_SESSION` | `financial-academy-mentor` | Valor do cabeçalho `x-opencode-session` exigido pelo gateway Go. |
| `MARKETLAB_ANTHROPIC_API_KEY` | vazio | Chave opcional da alternativa Anthropic (preferência do OpenCode Go quando ambas existem). |
| `MARKETLAB_MENTOR_MODEL` | `claude-sonnet-5-6` | Modelo Anthropic usado pelo mentor com LLM (alternativa). |

## Comandos

Todos os comandos devem ser executados na raiz do repositório.

```bash
# Testes (sem rede; provedores usam fixtures/mocks)
.venv/bin/python -m pytest -q        # ou: pytest -q

# Lint
ruff check .

# Tipos
mypy src

# Aplicação Streamlit (script de conveniência: cria/usa .venv e inicia)
./start.sh
# ou diretamente:
streamlit run src/marketlab/app/streamlit_app.py

# Migrações do banco (URL via MARKETLAB_DATABASE_URL ou alembic.ini)
alembic upgrade head
```

Observação sobre o banco: ao construir os serviços, a aplicação garante o
esquema de forma idempotente (`init_db`); as migrações Alembic em
`migrations/` evoluem o mesmo esquema. Sem `MARKETLAB_DATABASE_URL`, o
`alembic.ini` aponta para `sqlite:///./marketlab.db`.

## Páginas da aplicação

- **Explorador de Mercado** (`src/marketlab/app/pages/1_Explorer.py`):
  busca barras OHLCV sob demanda para um instrumento e período, exibe gráfico
  de preço com SMA, EMA e Bandas de Bollinger, tabela de barras, proveniência
  (provedor, horário de busca, atraso, ajuste, cache) e problemas de qualidade
  dos dados.
- **Estudo de Caso** (`src/marketlab/app/pages/2_Case_Study.py`): simula um
  aporte único entre duas datas com retorno total — entrada/saída em preços RAW
  com slippage, splits, dividendos creditados em caixa (sem reinvestimento),
  custos explícitos, conversão cambial com taxas registradas, benchmark CDI
  opcional e notas metodológicas.
- **Strategy Lab** (`src/marketlab/app/pages/3_Strategy_Lab.py`): configura
  estratégia (`sma_cross` ou `rsi_reversion`), parâmetros e controles de risco;
  executa backtest determinístico com benchmark CDI opcional; mostra métricas,
  curva de patrimônio, operações, ordens rejeitadas e o modelo de custos
  configurado em `config/costs.toml` (com alerta quando é o fallback padrão);
  permite pedir revisão pedagógica (backtest e robustez) ao mentor.
- **Paper Trading** (`src/marketlab/app/pages/4_Paper_Trading.py`): cria
  contas virtuais, registra ordens manuais a mercado/limitadas sobre a última
  cotação, processa/cancela ordens abertas, avalia estratégias sob demanda e
  mostra caixa, posições, patrimônio, P&L, ordens, operações e uma revisão
  pedagógica da carteira.
- **Mentor** (`src/marketlab/app/pages/5_Mentor.py`): revisões e conversa
  educacional com o mentor; perfil de aprendizagem e diário de estudos;
  histórico da conversa e última revisão. Sem chave de API, responde no modo
  determinístico.
- **Aprender** (`src/marketlab/app/pages/6_Learn.py`): navega os artigos
  Markdown validados em `docs/financial-products/`,
  `docs/technical-analysis/` e `docs/trading-strategies/`.

## Fontes de dados e limitações conhecidas

### Provedores

- **Yahoo Finance** via `yfinance` (sem chave): ações, ETFs, BDRs, FIIs e
  índices em B3, EUA, Europa e Ásia. É uma fonte **não oficial e com atraso**;
  pode mudar, limitar ou quebrar sem aviso. Timeframes suportados:
  `M1`, `M5`, `M15`, `M30`, `H1`, `D1`, `W1`, `MN1` (não há `H4` no adapter
  Yahoo). Fornece proventos e desdobramentos (`Dividends`, `Stock Splits`).
- **Binance** via REST público de spot (`/api/v3/klines` e
  `/api/v3/ticker/price`, sem chave): criptomoedas no namespace `CRYPTO`.
  Timeframes: `M1`, `M5`, `M15`, `M30`, `H1`, `H4`, `D1`, `W1`, `MN1`.
  Mercado spot 24/7, quantidades fracionárias, **não shortável por padrão** e
  sem eventos corporativos. Criptomoedas não geram dividendos/splits.
- **BCB (Banco Central do Brasil)** via SGS/PTAX (sem chave): séries
  macroeconômicas `CDI diário` (código 12), `Meta Selic` (432), `IPCA` (433) e
  `PTAX USD/BRL venda` (1). O câmbio PTAX é suportado apenas para `USD/BRL`.

É necessária **conexão com a internet** para buscar dados reais. A suíte de
testes usa fixtures e mocks e não acessa a rede. Nenhum dado é fabricado ou
simulado: falhas, símbolos desconhecidos e intervalos vazios geram erros
tipados (`ProviderError`/`DataUnavailableError`/`UnsupportedInstrumentError`).

### Cache, proveniência e qualidade

- Barras normalizadas são armazenadas em um lago **Parquet** sob
  `data/` (configurável por `MARKETLAB_DATA_DIR`), no layout
  `data/bars/<provider>/<namespace>/<symbol>/<timeframe>/<adjustment>/bars.parquet`,
  com proveniência embutida nos metadados Parquet (e cópia `meta.json`).
- O cache só é servido quando cobre todo o intervalo pedido; nesse caso a
  proveniência marca `served_from_cache=true`. Cotações mais recentes não são
  cacheadas.
- A proveniência exibida na UI inclui provedor, horário de busca, intervalo
  retornado, atraso (`realtime`, `delayed`, `end_of_day`, `unknown`), política
  de ajuste (`raw`) e indicação de cache.
- Toda busca passa por validação de qualidade: `no_data`,
  `duplicate_timestamp`, `non_monotonic`, `non_positive_price`,
  `negative_volume`, `invalid_ohlc`, `off_session` e `missing_bars`. Os
  problemas são reportados na UI; backtest e estudo de caso abortam em erros e
  aceitam avisos, que ficam visíveis.

## Mercados suportados e exemplos de instrumentos

Identificadores canônicos têm a forma `NAMESPACE:SYMBOL`:

| Namespace | Praça / moeda | Calendário | Exemplo |
| --- | --- | --- | --- |
| `B3` | B3 / BRL | `BVMF` | `B3:PETR4` |
| `NASDAQ` | Nasdaq / USD | `XNYS` | `NASDAQ:AAPL` |
| `NYSE` | NYSE / USD | `XNYS` | `NYSE:IBM` |
| `XETR` | Xetra / EUR | `XETR` | `XETR:SAP` |
| `XPAR` | Euronext Paris / EUR | `XPAR` | `XPAR:MC` |
| `XLON` | London / GBP | `XLON` | `XLON:HSBA` |
| `XTKS` | Tóquio / JPY | `XTKS` | `XTKS:7203` |
| `XHKG` | Hong Kong / HKD | `XHKG` | `XHKG:0700` |
| `CRYPTO` | Binance spot / moeda de cotação do par | `24/7` | `CRYPTO:BTCUSDT` |

Os namespaces de ações/ETFs são roteados para o Yahoo Finance e `CRYPTO` para
a Binance. Criptomoedas usam pares spot da Binance com sufixo de cotação
reconhecido (`USDT`, `USDC`, `FDUSD`, `BTC`, `ETH`, `BRL`, `EUR`); são
fracionárias, negociadas 24/7 e não shortáveis por padrão.

## Custos: `config/costs.toml`

Os custos de transação são explícitos e configuráveis; **nenhum custo é
escondido**. O arquivo `config/costs.toml` já vem com:

- um fallback explicitamente rotulado **`assumption_zero_costs`** — comissão,
  taxas de exchange e slippage zerados — que é apenas um *placeholder* de
  custo zero, com `source` declarando isso e `effective_date = 2026-12-31`;
- **modelos de regra comentados** (exemplos para B3 ações, B3 FII/ETF/BDR,
  Binance spot e ações internacionais) para você preencher com valores
  verificados.

Adicione regras verificadas citando a fonte e a data de vigência (por exemplo,
emolumentos e liquidação da B3, comissão da sua corretora, taxas da Binance):

```toml
[[rules]]
model_id = "minha_corretora_b3_acoes"
venue_code = "B3"
asset_class = "STOCK"
commission_fixed = "0"
commission_bps = "0"
exchange_fee_bps = "0.03"
slippage_bps = "5"
source = "Tabela oficial de custos — cite título, URL e data de acesso"
effective_date = "2027-01-01"
```

Resolução de especificidade: `venue_code + asset_class` > `venue_code` >
`asset_class` > `fallback`. Todo relatório (Estudo de Caso, backtest e
metodologia) exibe `model_id`, `source` e `effective_date`, e sinaliza quando o
modelo usado é o padrão/fallback (`cost_is_default`). Fórmulas (em bps,
`1 bps = 1/10000`): `commission = commission_fixed + commission_bps/10000 ×
notional`; `exchange_fees = exchange_fee_bps/10000 × notional`; slippage é
embutido no preço de execução (compra paga mais, venda recebe menos); custos em
caixa = comissão + taxas de exchange.

## Paper trading

- **Uma conta = um instrumento e uma moeda** (a moeda de cotação do
  instrumento). Para cada instrumento/moeda, crie uma conta separada.
- Ordens a mercado e limitadas executam contra a **última cotação** do
  provedor com o slippage e os custos do modelo configurado; ordens limitadas
  não negociáveis ficam `PENDING` e podem ser processadas manualmente;
  rejeições registram o motivo.
- O paper trading é um simulador educacional: ordens podem ser enviadas a
  qualquer momento (inclusive fora do horário de negociação da bolsa ou em
  feriados) e são executadas ao último preço disponível na cotação, com o
  horário do pedido como timestamp da simulação; a proveniência/atraso da
  cotação é exibida na interface. O backtest continua respeitando o calendário
  de sessões do instrumento.
- **Preenchimento integral apenas**: não há execuções parciais nem livro de
  ofertas/profundidade.
- **A avaliação de estratégias é disparada pelo usuário** ("Avaliar agora");
  cada estratégia guarda o cursor da última barra diária avaliada para não
  disparar o mesmo sinal duas vezes. Não há agendador/worker executando em
  segundo plano.
- O estado é persistido em banco (SQLite por padrão em
  `./marketlab.db`; PostgreSQL via `MARKETLAB_DATABASE_URL`). A cada operação o
  estado é reconstruído a partir dos preenchimentos persistidos, tornando
  reinícios reproduzíveis.

## Mentor

- O **diagnóstico determinístico** está sempre disponível e não usa LLM: gera
  pacotes de revisão rotulados (forças, riscos, perguntas e exercícios) a
  partir de backtests, robustez de estratégias, estudos de caso e carteiras de
  paper trading, além de revisão conversacional por regras.
- O **LLM fundamentado** é opcional: o provedor padrão é o **OpenCode Go**
  (chave `OPENCODE_API_KEY`, modelo padrão `deepseek-v4.1-flash`; sem pacote
  extra) e a alternativa Anthropic requer `pip install -e ".[llm]"` e
  `MARKETLAB_ANTHROPIC_API_KEY`. Ele recebe apenas o pacote determinístico, o
  perfil do estudante, o diário, revisões anteriores (trechos), o histórico
  recente da conversa (últimos 10 turnos), trechos do material didático e a
  pergunta.
- As respostas devem separar **Fatos**, **Interpretações** e **Hipóteses** e
  citar referências; o mentor **não dá recomendações de compra/venda, não
  prevê retornos e não garante rentabilidade**.
- A saída do LLM passa por uma verificação de *grounding*: todo número na
  resposta deve aparecer no contexto fornecido; números não encontrados geram
  **avisos de grounding** exibidos na interface. A verificação é textual
  (substring exata após normalizar vírgula decimal), não semântica.

## Limitações explícitas

- **Não há negociação real**: nenhuma ordem é enviada a corretora ou bolsa;
  não existe código de roteamento/execução real.
- **Não há cálculo nem orientação tributária**: impostos, IR, retenção na
  fonte e obrigações fiscais não são modelados; o material de renda fixa é
  educacional.
- **Viés de sobrevivência**: o universo usa apenas instrumentos listados
  atualmente; fontes gratuitas não fornecem histórico de ativos deslistados.
  Rankings de "melhor estratégia" não são livres desse viés.
- **Sem streaming intradiário**: não há websockets nem cotações em tempo real
  contínuo; as consultas são sob demanda e as cotações mais recentes podem
  estar atrasadas.
- **Alavancagem/margem limitada**: compras a descoberto só são permitidas para
  instrumentos explicitamente `shortable` (com `margin_requirement` e
  `borrow_cost_annual` declarados) e exigem margem; **não há empréstimo de
  margem para posições compradas** (compras exigem caixa integral) e o custo
  de aluguel (`borrow_cost_annual`) não é acumulado no simulador no MVP.
- **Eventos corporativos simplificados**: usam apenas a data ex
  (`ex_date`) do provedor, sem modelagem de data de registro/posse; no Estudo
  de Caso os dividendos são creditados em caixa e **não reinvestidos**; o
  paper trading não aplica proventos/desdobramentos automaticamente no MVP.
  Quando o provedor não suporta ou não fornece eventos corporativos, o
  backtest e o estudo de caso não abortam: o resultado é rotulado
  explicitamente como **retorno apenas de preço (price-return only)**, pois
  dividendos e splits podem estar ausentes. Dividendos sobre posições vendidas
  que deixariam o caixa negativo são rejeitados com `DomainError`.
- **Modelo de custos padrão é placeholder**: `assumption_zero_costs` zera
  custos até que o usuário adicione regras verificadas em `config/costs.toml`.
- **Avisos `off_session` em barras diárias do Yahoo**: os timestamps diários
  do Yahoo podem não coincidir com a abertura da sessão no calendário (por
  exemplo, meia-noite local em vez da abertura), gerando avisos informativos
  de qualidade; os dados continuam utilizáveis.
- **Paper trading usa instantâneos de cotação**: o preenchimento ocorre na
  última cotação disponível no momento da ação do usuário (mesmo fora do
  horário de negociação), com custos e slippage configurados; preços reais
  podem diferir.
- **Preços do Yahoo quantizados a 8 casas decimais**: os valores numéricos
  retornados como float são arredondados (`ROUND_HALF_UP`, 8 casas) para
  armazenamento exato em Decimal/Parquet sem ruído de ponto flutuante.
- **Conteúdo educacional não é recomendação de investimento** e desempenho
  passado não garante resultados futuros.
- Outras simplificações: intervalo do Yahoo não inclui `H4`; busca de
  instrumentos na Binance retorna lista vazia; o histórico de cripto não tem
  eventos corporativos; o simulated broker mantém uma única posição líquida por
  instrumento e não há preenchimentos parciais.

## Testes

```bash
.venv/bin/python -m pytest -q
```

A suíte é determinística e **não requer rede**: os testes de provedores usam
fixtures/mocks (`yfinance`, Binance e BCB simulados), e os testes de UI usam
Streamlit em modo de teste. Apenas a execução da aplicação com dados reais faz
requisições aos provedores e precisa de internet.

## Documentação

- [`docs/architecture.md`](docs/architecture.md) — arquitetura, módulos, fluxos
  de dados, tempo/calendários, dinheiro/câmbio, armazenamento e simulador.
- [`docs/roadmap.md`](docs/roadmap.md) — fases 0–5, o que está pronto no MVP e
  o que foi adiado.
- [`docs/decisions/`](docs/decisions/) — ADRs (decisões arquiteturais).
- [`docs/financial-products/`](docs/financial-products/),
  [`docs/technical-analysis/`](docs/technical-analysis/) e
  [`docs/trading-strategies/`](docs/trading-strategies/) — material didático em
  inglês com termos importantes em português (também exibido na página
  Aprender).
- [`docs/superpowers/specs/2026-12-31-financial-market-lab-design.md`](docs/superpowers/specs/2026-12-31-financial-market-lab-design.md)
  — especificação de design do projeto.
