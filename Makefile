PYTHON ?= python

.PHONY: test compile doctor run docker-up

test:
	$(PYTHON) -m pytest -v

compile:
	$(PYTHON) -m compileall -q app tests

doctor:
	$(PYTHON) -m app.env_doctor

run:
	uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1

docker-up:
	docker compose up -d --build
