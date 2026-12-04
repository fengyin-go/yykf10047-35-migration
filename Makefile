.PHONY: install backend frontend

install:
	cd backend && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm ci

backend:
	cd backend && ./run.sh

migrate-dates:
	cd backend && .venv/bin/python migrate_observation_dates.py

migrate-dates-dry:
	cd backend && .venv/bin/python migrate_observation_dates.py --dry-run

frontend:
	cd frontend && npm run dev
