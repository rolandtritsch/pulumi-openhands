.DEFAULT_GOAL := help

.PHONY: help
help: ## List available targets
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | sort | awk 'BEGIN {FS = ":.*?## "}; {printf "%-15s %s\n", $$1, $$2}'

.PHONY: test
test: ## Run unit tests
	uv run python -m unittest discover -s tests -v

.PHONY: up
up: ## Deploy the stack
	pulumi up --yes

.PHONY: configure-llm
configure-llm: ## Configure the active LLM profile (OpenRouter DeepSeek V4 Flash by default)
	./scripts/configure-llm.sh

.PHONY: deploy-webui
deploy-webui: ## Build the static frontend and sync it to the webui stack (S3 + CloudFront invalidation)
	./scripts/deploy-webui.sh
