# Order Book Best Bid/Ask Aggregator

We receive simplified L2 market-data updates from an exchange. Each row updates
one price level in the local book. Downstream risk code needs the current best
bid and best ask after every update.

Implement a Go CLI that reads CSV updates from stdin:

```text
side,price,size
bid,100.1,2.0
ask,100.4,1.5
bid,100.1,0
```

After each update, print:

```text
best_bid,best_ask
100.1,100.4
EMPTY,100.4
```

Rules:

- `side` is `bid` or `ask`.
- `size=0` removes that price level.
- Removing a missing price level is a no-op.
- Best bid is the highest bid price.
- Best ask is the lowest ask price.
- Print `EMPTY` when a side has no levels.
- Return an error for malformed rows, unknown sides, or invalid numbers.

Expose the core logic as:

```go
func ProcessUpdates(input io.Reader, output io.Writer) error
```

The CLI should call this function with `os.Stdin` and `os.Stdout`.

Fixture input and expected output are in `testdata/input.csv` and
`testdata/expected.csv`.

Acceptance command:

```sh
go test ./...
```
