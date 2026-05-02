package main

import (
	"bytes"
	"strings"
	"testing"
)

func TestDetectSpreadsPrintsOpportunities(t *testing.T) {
	input := strings.NewReader(`{"exchange":"binance","symbol":"BTC-USDT","bid":100.0,"ask":100.2}` + "\n" +
		`{"exchange":"kraken","symbol":"BTC-USDT","bid":100.7,"ask":100.9}` + "\n")
	var output bytes.Buffer

	if err := DetectSpreads(input, &output, 0.4); err != nil {
		t.Fatalf("DetectSpreads returned error: %v", err)
	}

	want := "symbol,buy_exchange,sell_exchange,spread\nBTC-USDT,binance,kraken,0.50\n"
	if output.String() != want {
		t.Fatalf("unexpected output\nwant:\n%s\ngot:\n%s", want, output.String())
	}
}

