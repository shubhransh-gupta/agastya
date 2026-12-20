.PHONY: setup app serve demo doctor dmg bench-speed test clean

setup:
	uv sync --extra dev

app:
	bash scripts/install.sh

serve:
	uv run agastya serve

demo:
	uv run agastya demo --goal "scroll down"

doctor:
	uv run agastya doctor

dmg:
	bash scripts/build_dmg.sh

bench-speed:
	uv run python scripts/bench_speed.py

test:
	uv run pytest -v

clean:
	rm -rf build dist macos/.build .pytest_cache
