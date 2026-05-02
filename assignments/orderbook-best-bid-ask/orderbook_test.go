package main

import (
	"bytes"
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

