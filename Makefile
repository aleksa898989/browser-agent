-include runner.mk

RUNNER ?= raglab-runner
RUNNER_DIR ?= browser-agent
LLMS ?= qwen2.5:3b qwen2.5:7b

.PHONY: setup test lint bench bench-claude report serve show runner-sync runner-setup runner-pull

setup:
	uv sync --extra anthropic
	uv run playwright install chromium

test:
	uv run pytest

lint:
	uv run ruff check .

bench:
	uv run browser-agent bench configs/local-models.yaml

bench-claude:
	uv run browser-agent bench configs/claude.yaml

report:
	uv run browser-agent report --update-readme

serve:
	uv run browser-agent serve

show:
	uv run browser-agent show results/local-models/runs.jsonl

REMOTE = export PATH=$$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$$PATH; cd $(RUNNER_DIR) &&

runner-sync:
	rsync -az --delete --exclude .git --exclude .venv --exclude results --exclude runner.mk ./ $(RUNNER):$(RUNNER_DIR)/

runner-pull:
	-rsync -az $(RUNNER):$(RUNNER_DIR)/results/ ./results/

runner-setup: runner-sync
	ssh $(RUNNER) '$(REMOTE) make setup && for m in $(LLMS); do ollama pull $$m; done'

runner-%: runner-sync
	caffeinate -i ssh -t $(RUNNER) '$(REMOTE) caffeinate -i make $*'; \
		status=$$?; $(MAKE) runner-pull; exit $$status
