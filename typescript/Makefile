.PHONY: doctor typecheck test check

doctor:
	@node --version
	@tsc --version

typecheck:
	tsc --noEmit

test:
	node --test tests/*.test.ts

check: typecheck test
