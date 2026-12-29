ifndef PYTHON
PYTHON = $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
REQUIREMENTS_ENV = .venv/bin/python
endif
.PHONY: ski-plan requirements tokens install-daily-refresh help
ski-plan:
	$(PYTHON) scripts/forecast.py

requirements: $(REQUIREMENTS_ENV)
	$(PYTHON) -m pip install -r requirements.txt

.venv/bin/python:
	python3 -m venv .venv

tokens:
	$(PYTHON) scripts/google_auth.py

install-daily-refresh:
	$(PYTHON) scripts/install_daily_refresh.py

help:
	@printf '%s\n' \
		'Run make to refresh the outlook and update the configured Google Doc.' \
		'Run make requirements to install Python dependencies, including Playwright.' \
		'Run make tokens to verify or sign in to the configured Google account.' \
		'Run make install-daily-refresh to schedule a 7 p.m. daily refresh in cron.'
