# OpenAlgo integration

## Evaluation

The `marketcalls/openalgo` repository was inspected at commit `d043002c976089f16d903448eb170219d27e2c14`. The CoinDCX broker plugin contains read-only public market-data implementations for spot and perpetual futures, including quote/multi-quote, depth, history, and streaming adapters. Its market-data provider does not use CoinDCX credentials, but consuming it through OpenAlgo's REST API still requires a running OpenAlgo instance and an OpenAlgo application API key.

OpenAlgo is a complete self-hosted application, not a small connector dependency. Its repository is licensed AGPL-3.0. The CoinDCX adapter source also contains options-related code and endpoints not established by the reviewed official CoinDCX documentation; GammaHive must not infer CoinDCX options support from that code.

## GammaHive decision

OpenAlgo is not bundled, copied, forked, or installed by GammaHive. GammaHive currently calls only officially documented public CoinDCX endpoints through its own read-only adapter. This keeps the application independent of an additional trading runtime and avoids coupling market-data availability to OpenAlgo's session/API-key setup.

This is a deliberate initial implementation choice, not an assertion that OpenAlgo lacks CoinDCX market data. If an optional OpenAlgo integration is later added, it must remain a separate service boundary, use only documented OpenAlgo REST/WebSocket interfaces, and be reviewed for AGPL-3.0 distribution obligations. No OpenAlgo-generated order, options, or account capability is enabled in GammaHive.

## References

- [OpenAlgo CoinDCX broker adapter](https://github.com/marketcalls/openalgo/tree/main/broker/coindcx)
- [OpenAlgo v1 API](https://docs.openalgo.in/api-documentation/v1.md)
- [OpenAlgo installation](https://docs.openalgo.in/installation-guidelines/getting-started.md)
- [OpenAlgo license](https://github.com/marketcalls/openalgo/blob/main/License.md)
