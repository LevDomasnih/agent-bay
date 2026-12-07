.PHONY: test lint demo

test:   ## unit tests (stdlib only)
	nice -n 10 python3 -m unittest discover -s tests

lint:   ## ruff
	uvx ruff check .

demo:   ## render the README GIFs (needs vhs: brew install vhs); one scene: make demo SCENES=capacity
	docs/demo/render.sh
