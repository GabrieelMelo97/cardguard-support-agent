.PHONY: setup seed run-api run-ui eval test lint format infra-validate clean

PYTHON ?= .venv/bin/python
UV ?= uv

setup:
	$(UV) venv --python 3.11
	$(UV) pip install -e ".[dev]"

seed:
	$(PYTHON) -c "from cardguard.domain.repository import CardGuardRepository; CardGuardRepository().seed_demo_data()"

run-api:
	$(PYTHON) -m uvicorn cardguard.api.main:app --host 0.0.0.0 --port 8000 --reload

run-ui:
	$(PYTHON) -m streamlit run src/cardguard/ui/app.py

eval:
	$(PYTHON) evals/run_evals.py

test:
	$(PYTHON) -m pytest

lint:
	$(PYTHON) -m ruff check src tests evals
	$(PYTHON) -m ruff format --check src tests evals

format:
	$(PYTHON) -m ruff check --fix src tests evals
	$(PYTHON) -m ruff format src tests evals

infra-validate:
	terraform fmt -check -recursive infra/terraform
	terraform -chdir=infra/terraform/environments/dev init -backend=false
	terraform -chdir=infra/terraform/environments/dev validate

clean:
	rm -rf .pytest_cache .ruff_cache data/*.db data/*.db-* htmlcov .coverage
