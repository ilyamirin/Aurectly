package main

import (
	"bytes"
	"os"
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

func TestDetectSpreadsMatchesFixture(t *testing.T) {
	input, err := os.Open("testdata/input.ndjson")
	if err != nil {
		t.Fatalf("open fixture: %v", err)
	}
	defer input.Close()
	want, err := os.ReadFile("testdata/expected.csv")
	if err != nil {
		t.Fatalf("read expected fixture: %v", err)
	}
	var output bytes.Buffer

	if err := DetectSpreads(input, &output, 0.5); err != nil {
		t.Fatalf("DetectSpreads returned error: %v", err)
	}

	if output.String() != string(want) {
		t.Fatalf("unexpected fixture output\nwant:\n%s\ngot:\n%s", string(want), output.String())
	}
}

func TestDetectSpreadsKeepsSymbolsSeparateAndIncludesThresholdBoundary(t *testing.T) {
	input := strings.NewReader(
		`{"exchange":"binance","symbol":"BTC-USDT","bid":100.0,"ask":100.2}` + "\n" +
			`{"exchange":"kraken","symbol":"ETH-USDT","bid":100.9,"ask":101.1}` + "\n" +
			`{"exchange":"coinbase","symbol":"BTC-USDT","bid":100.7,"ask":100.9}` + "\n")
	var output bytes.Buffer

	if err := DetectSpreads(input, &output, 0.5); err != nil {
		t.Fatalf("DetectSpreads returned error: %v", err)
	}

	want := "symbol,buy_exchange,sell_exchange,spread\nBTC-USDT,binance,coinbase,0.50\n"
	if output.String() != want {
		t.Fatalf("unexpected output\nwant:\n%s\ngot:\n%s", want, output.String())
	}
}

func TestDetectSpreadsRejectsMalformedJSON(t *testing.T) {
	input := strings.NewReader(`{"exchange":"binance","symbol":"BTC-USDT","bid":100.0,"ask":100.2}` + "\n" + `{bad json}` + "\n")
	var output bytes.Buffer

	if err := DetectSpreads(input, &output, 0.5); err == nil {
		t.Fatal("expected error for malformed JSON")
	}
}
