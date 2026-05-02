# Cross-Exchange Spread Detector

Implement a Go CLI that reads newline-delimited JSON ticks from stdin:

```json
{"exchange":"binance","symbol":"BTC-USDT","bid":100.0,"ask":100.2}
{"exchange":"kraken","symbol":"BTC-USDT","bid":100.6,"ask":100.8}
```

Print an opportunity when highest bid minus lowest ask is at least the configured threshold.

For this MVP, expose:

```go
func DetectSpreads(input io.Reader, output io.Writer, threshold float64) error
```

Output format:

```text
symbol,buy_exchange,sell_exchange,spread
BTC-USDT,binance,kraken,0.40
```

