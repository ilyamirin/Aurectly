import unittest
import shutil

from aurecly_recruiter_tools.homework import evaluate_homework_submission, extract_fenced_files


class HomeworkExtractionTest(unittest.TestCase):
    def test_extracts_fenced_files_with_crlf_email_line_endings(self) -> None:
        body = "```go.mod\r\nmodule candidate/orderbook\r\n```\r\n\r\n```main.go\r\npackage main\r\n```\r\n"

        files = extract_fenced_files(body)

        self.assertIn("go.mod", files)
        self.assertIn("main.go", files)

    def test_evaluator_copies_assignment_testdata(self) -> None:
        if not shutil.which("go"):
            self.skipTest("go executable is not available")
        body = """
```go.mod
module candidate/orderbook

go 1.24
```

```main.go
package main

import (
    "encoding/csv"
    "fmt"
    "io"
    "sort"
    "strconv"
)

func ProcessUpdates(input io.Reader, output io.Writer) error {
    reader := csv.NewReader(input)
    records, err := reader.ReadAll()
    if err != nil { return err }
    bids := map[float64]float64{}
    asks := map[float64]float64{}
    fmt.Fprintln(output, "best_bid,best_ask")
    for i, row := range records {
        if i == 0 { continue }
        if len(row) != 3 { return fmt.Errorf("bad row") }
        price, err := strconv.ParseFloat(row[1], 64)
        if err != nil { return err }
        size, err := strconv.ParseFloat(row[2], 64)
        if err != nil { return err }
        var book map[float64]float64
        switch row[0] {
        case "bid": book = bids
        case "ask": book = asks
        default: return fmt.Errorf("bad side")
        }
        if size == 0 { delete(book, price) } else { book[price] = size }
        fmt.Fprintf(output, "%s,%s\\n", bestBid(bids), bestAsk(asks))
    }
    return nil
}

func bestBid(book map[float64]float64) string {
    if len(book) == 0 { return "EMPTY" }
    prices := make([]float64, 0, len(book))
    for price := range book { prices = append(prices, price) }
    sort.Float64s(prices)
    return strconv.FormatFloat(prices[len(prices)-1], 'f', -1, 64)
}

func bestAsk(book map[float64]float64) string {
    if len(book) == 0 { return "EMPTY" }
    prices := make([]float64, 0, len(book))
    for price := range book { prices = append(prices, price) }
    sort.Float64s(prices)
    return strconv.FormatFloat(prices[0], 'f', -1, 64)
}
```
"""

        result = evaluate_homework_submission(body, "orderbook-best-bid-ask", "assignments")

        self.assertTrue(result["passed"], result["output"])


if __name__ == "__main__":
    unittest.main()
