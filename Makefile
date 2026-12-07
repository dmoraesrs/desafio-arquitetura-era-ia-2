# Comandos da suíte e do gate. Rode com o ambiente no ar (docker compose up -d --build --wait),
# de preferência recém-subido com docker compose down -v.
PYTHON ?= python3

.PHONY: up up-dev down eval gate

up:
	cp -n .env.example .env 2>/dev/null || true
	docker compose up -d --build --wait

up-dev:
	APP_ENV=development docker compose up -d --build --wait app

down:
	docker compose down -v

eval:
	$(PYTHON) evals/suite.py

gate:
	$(PYTHON) evals/gate.py
