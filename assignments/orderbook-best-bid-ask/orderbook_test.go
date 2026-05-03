package main

import (
	"bytes"
	"os"
	"strings"
	"testing"
)

func TestProcessUpdatesPrintsBestBidAsk(t *testing.T) {
	input := strings.NewReader("side,price,size\nbid,100.1,2\nask,100.4,1\nbid,100.2,3\nbid,100.2,0\n")
	var output bytes.Buffer

	if err := ProcessUpdates(input, &output); err != nil {
		t.Fatalf("ProcessUpdates returned error: %v", err)
	}

	want := "best_bid,best_ask\n100.1,EMPTY\n100.1,100.4\n100.2,100.4\n100.1,100.4\n"
	if output.String() != want {
		t.Fatalf("unexpected output\nwant:\n%s\ngot:\n%s", want, output.String())
	}
}

func TestProcessUpdatesMatchesFixture(t *testing.T) {
	input, err := os.Open("testdata/input.csv")
	if err != nil {
		t.Fatalf("open fixture: %v", err)
	}
	defer input.Close()
	want, err := os.ReadFile("testdata/expected.csv")
	if err != nil {
		t.Fatalf("read expected fixture: %v", err)
	}
	var output bytes.Buffer

	if err := ProcessUpdates(input, &output); err != nil {
		t.Fatalf("ProcessUpdates returned error: %v", err)
	}

	if output.String() != string(want) {
		t.Fatalf("unexpected fixture output\nwant:\n%s\ngot:\n%s", string(want), output.String())
	}
}

func TestProcessUpdatesHandlesDeletesAndEmptySides(t *testing.T) {
	input := strings.NewReader("side,price,size\nbid,10,1\nbid,11,1\nbid,11,0\nask,12,1\nask,12,0\nbid,9,0\n")
	var output bytes.Buffer

	if err := ProcessUpdates(input, &output); err != nil {
		t.Fatalf("ProcessUpdates returned error: %v", err)
	}

	want := "best_bid,best_ask\n10,EMPTY\n11,EMPTY\n10,EMPTY\n10,12\n10,EMPTY\n10,EMPTY\n"
	if output.String() != want {
		t.Fatalf("unexpected output\nwant:\n%s\ngot:\n%s", want, output.String())
	}
}

func TestProcessUpdatesRejectsMalformedRows(t *testing.T) {
	input := strings.NewReader("side,price,size\nfoo,10,1\n")
	var output bytes.Buffer

	if err := ProcessUpdates(input, &output); err == nil {
		t.Fatal("expected error for unknown side")
	}
}
