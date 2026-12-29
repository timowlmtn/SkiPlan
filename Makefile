PYTHON ?= python3

.PHONY: ski-plan help
ski-plan:
	$(PYTHON) scripts/forecast.py

help:
	@printf '%s\n' 'Run make to get the travel recommendation and four-week outlook.'
