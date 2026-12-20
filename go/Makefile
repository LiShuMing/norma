.PHONY: doctor fmt fmt-check lint test check

doctor:
	@go version
	@command -v gofmt >/dev/null && echo "gofmt: ok"
	@if command -v golangci-lint >/dev/null; then golangci-lint --version; else echo "golangci-lint: missing (optional locally)"; fi

fmt:
	gofmt -w .

fmt-check:
	@out=$$(gofmt -l .); if [ -n "$$out" ]; then echo "Unformatted Go files:"; echo "$$out"; exit 1; fi

lint: fmt-check
	go vet ./...
	@if command -v golangci-lint >/dev/null; then golangci-lint run; else echo "skip golangci-lint (not installed)"; fi

test:
	go test -race -count=1 ./...

check: lint test
