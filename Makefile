ifndef PYTHON
PYTHON = $(if $(wildcard .venv/bin/python),.venv/bin/python,python3)
REQUIREMENTS_ENV = .venv/bin/python
endif
.PHONY: ski-plan requirements browser-login tokens install-daily-refresh help
ski-plan:
	$(PYTHON) scripts/forecast.py

requirements: $(REQUIREMENTS_ENV)
	$(PYTHON) -m pip install -r requirements.txt

.venv/bin/python:
	python3 -m venv .venv

browser-login:
	$(PYTHON) scripts/publish_outlook.py --browser-login

tokens:
	$(PYTHON) scripts/publish_outlook.py --browser-status

install-daily-refresh:
	$(PYTHON) scripts/install_daily_refresh.py

help:
	@printf '%s\n' \
		'Run make to get the travel recommendation and four-week outlook.' \
		'Run make requirements to install Python dependencies.' \
		'Run make browser-login to sign in to Google Docs in Chrome.' \
		'Run make tokens to show the browser session confirmation and expiration.' \
		'Run make install-daily-refresh to schedule a 7 p.m. daily refresh in cron.'
