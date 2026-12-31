# CoinDCX integration

## Current implementation

GammaHive provides authenticated, read-only API routes for officially documented public CoinDCX spot and perpetual-futures market data. Public upstream requests do not use exchange credentials. GammaHive authenticates its own API routes with the user's Supabase access token.

The dashboard loads up to ten active USDT spot markets through the backend, ranked by estimated 24-hour turnover (last price multiplied by reported volume), and subscribes to CoinDCX's public `currentPrices@spot@10s` Socket.IO channel for live price updates. The stream uses no API key, reconnects after disconnection, and is closed when the dashboard unmounts. A failed REST request is shown as unavailable; example prices are not substituted.

Signed account reads and experimental, explicitly approved futures orders are separate from the public market adapter. Real trading is disabled by default. Options data remains unsupported until verified against current official documentation.

## Verified public REST capabilities

The adapter uses fixed CoinDCX hosts, bounded concurrency, connection/read timeouts, response-schema validation, and no automatic retries. Invalid upstream data and upstream failures are returned as explicit gateway errors. Upstream HTTP 429 responses become HTTP 503 and preserve a numeric `Retry-After` value when provided. Request parameters are validated before reaching the provider.

| Capability | CoinDCX endpoint | GammaHive route |
| --- | --- | --- |
| Spot markets | `GET https://api.coindcx.com/exchange/v1/markets` | `GET /api/v1/integrations/coindcx/spot/markets` |
| Spot market details | `GET https://api.coindcx.com/exchange/v1/markets_details` | `GET /api/v1/integrations/coindcx/spot/market-details` |
| Spot tickers | `GET https://api.coindcx.com/exchange/ticker` | `GET /api/v1/integrations/coindcx/spot/tickers` |
| Spot candles | `GET https://public.coindcx.com/market_data/candles/` | `GET /api/v1/integrations/coindcx/spot/{pair}/candles` |
| Recent spot trades | `GET https://api.coindcx.com/market_data/trade_history` | `GET /api/v1/integrations/coindcx/spot/{pair}/trades` |
| Spot order book | `GET https://api.coindcx.com/market_data/orderbook` | `GET /api/v1/integrations/coindcx/spot/{pair}/order-book` |
| Futures instruments | `GET https://api.coindcx.com/exchange/v1/derivatives/futures/data/active_instruments` | `GET /api/v1/integrations/coindcx/futures/{INR|USDT}/instruments` |
| Futures instrument details | `GET https://api.coindcx.com/exchange/v1/derivatives/futures/data/instrument` | `GET /api/v1/integrations/coindcx/futures/{INR|USDT}/{pair}/instrument` |
| Recent futures trades | `GET https://api.coindcx.com/exchange/v1/derivatives/futures/data/trades` | `GET /api/v1/integrations/coindcx/futures/{pair}/trades` |
| Futures order book | `GET https://public.coindcx.com/market_data/v3/orderbook/{pair}-futures/{depth}` | `GET /api/v1/integrations/coindcx/futures/{pair}/order-book` |
| Futures candles | `GET https://public.coindcx.com/market_data/candlesticks` | `GET /api/v1/integrations/coindcx/futures/{pair}/candles` |

All GammaHive routes above, including capability and connection checks, require a valid Supabase bearer token. The public connection test calls the markets endpoint and reports the number of markets returned. Numeric exchange values are parsed as decimals to avoid losing precision.

Pair values use CoinDCX's documented form, for example `B-BTC_USDT`. The newer official Candles help page uses the public host and lists intervals from `1m` through `1M`; the older API reference lists the `api.coindcx.com` host and only `1m`, `15m`, `1h`, and `1d`. GammaHive uses the public host and conservatively accepts only the four intervals documented in both references, with a maximum of 1,000 bars. Futures candles accept the documented resolutions `1`, `5`, `60`, and `1D`, with `from`/`to` Unix timestamps in seconds. Spot order-book depths follow the official `[1, 5, 10, 20, 50, 100, 200]` list; futures books accept 10, 20, or 50 levels. The recent-trade route caps each response at 500 records as a GammaHive safeguard.

## Streaming status

CoinDCX's official docs describe public spot Socket.IO channels for current prices, per-market prices and trades, candles, and order-book snapshots/updates at `https://stream-spot.coindcx.com`. GammaHive currently implements only the public aggregate price channel `currentPrices@spot@10s` in the dashboard; other spot stream types are documented but not wired into the product. The stream wraps its `data` field as JSON text; GammaHive parses and validates that payload before updating a displayed price.

The CoinDCX API reference also documents public futures market-data endpoints and a futures WebSocket section. GammaHive currently implements futures REST reads only; futures streaming remains pending. Stream message intervals and shapes are provider-defined. The dashboard reports socket connection and data-update status separately.

## Authenticated and unsupported capabilities

- CoinDCX authenticated REST calls use signed requests and are not needed for public market data. Signed account balances, history, and positions use per-user credentials encrypted by the backend before storage in Supabase; see [local deployment](LOCAL_DEPLOYMENT.md) for prerequisites.
- CoinDCX documents spot and perpetual-futures market data. The reviewed public docs do not establish an officially supported crypto-options chain, options quotes, or options-position endpoint for this integration. OpenAlgo code that references options hosts/endpoints is not sufficient evidence.
- Experimental futures order placement is disabled by default and requires explicit approval. Options execution remains manual-only.

The manual options calculator accepts user-supplied terms and market inputs; it is not connected to a CoinDCX options feed and does not verify contract specifications or produce executable quotes. It supports only European, cash-linear theoretical valuation. The app supports unverified options proposal drafts and separate user-reported records of already executed trades, but no options order placement.

The public endpoint documentation does not provide one consistent, explicit rate-limit contract for every route. GammaHive does not run a polling loop against REST; it bounds concurrent requests and uses finite timeouts. A CoinDCX HTTP error, malformed response, timeout, or connection failure is surfaced rather than presented as live data.

CoinDCX API terms section 2.3(c) prohibit redistributing, displaying, or disseminating market data and derived works to third parties. GammaHive currently assumes private, single-user self-hosted use. Do not expose these market views as a public or multi-tenant service without first obtaining appropriate CoinDCX authorization.

## Live verification

On 2026-12-28, the documented public spot and futures read endpoints were queried without exchange credentials. Markets, market details, tickers, candles, spot/futures trades, and spot/futures books returned successful responses; representative responses also passed GammaHive's Pydantic validation. These are point-in-time checks, not a guarantee of future provider availability. Mock-based tests cover validation and failure handling without relying on live exchange data.

## OpenAlgo decision

OpenAlgo's CoinDCX source was inspected at commit `d043002c976089f16d903448eb170219d27e2c14`. Its broker adapter implements public spot and perpetual-futures quotes, multi-quotes, depth, history, and WebSocket streaming. The generic OpenAlgo REST API requires an OpenAlgo application API key and a running/configured OpenAlgo instance; OpenAlgo is a separate self-hosted trading application rather than a lightweight adapter library. The repository is AGPL-3.0.

GammaHive does not bundle, copy, or install the OpenAlgo application. Its public market-data surface is currently implemented against CoinDCX's official documented endpoints, without importing OpenAlgo code. This avoids adding a second required runtime and preserves a smaller read-only trust boundary. Revisit an optional, separately licensed OpenAlgo service integration only if a concrete requirement benefits from its normalized broker API.

## Official references

- [CoinDCX API reference](https://docs.coindcx.com/)
- [CoinDCX spot candles help page](https://coindcx.com/api/help/Market%20Data%20on%20CoinDCX%20API/Candles)
- [CoinDCX API terms](https://docs.coindcx.com/#terms-and-conditions)
- [CoinDCX OpenAlgo connector](https://github.com/marketcalls/openalgo/tree/main/broker/coindcx)
- [OpenAlgo API documentation](https://docs.openalgo.in/api-documentation/v1.md)
- [OpenAlgo installation and licensing](https://github.com/marketcalls/openalgo)
