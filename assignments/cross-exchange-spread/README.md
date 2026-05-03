# Cross-Exchange Spread Detector

We ingest best bid/ask ticks from multiple exchanges. The trading desk wants a
small detector that prints obvious cross-exchange opportunities for the same
symbol when the spread is large enough.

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

Rules:

- Compare quotes only within the same `symbol`.
- `buy_exchange` is the exchange with the lowest ask.
- `sell_exchange` is the exchange with the highest bid.
- Print the CSV header once before opportunities.
- Format `spread` with two digits after the decimal point.
- Return an error for malformed JSON or missing/invalid fields.

The CLI should call `DetectSpreads(os.Stdin, os.Stdout, threshold)`; using a
constant threshold in `main` is fine for this MVP.

Fixture input and expected output are in `testdata/input.ndjson` and
`testdata/expected.csv`.

Acceptance command:

```sh
go test ./...
```
