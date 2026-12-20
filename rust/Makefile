.PHONY: doctor fmt fmt-check lint test check

doctor:
	@rustc --version
	@cargo --version
	@rustfmt --version
	@cargo clippy --version

fmt:
	cargo fmt --all

fmt-check:
	cargo fmt --all -- --check

lint: fmt-check
	cargo clippy --workspace --all-targets -- -D warnings
	RUSTDOCFLAGS="-D warnings" cargo doc --workspace --no-deps

test:
	cargo test --workspace

check: lint test
