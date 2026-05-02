# Order Book Best Bid/Ask Aggregator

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
- Best bid is the highest bid price.
- Best ask is the lowest ask price.
- Print `EMPTY` when a side has no levels.

