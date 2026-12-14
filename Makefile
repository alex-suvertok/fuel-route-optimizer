COMPOSE ?= docker compose
WEB_SERVICE := web
DB_SERVICE := db
FORCE ?= 0
# Intentionally empty by default (command-line USERNAME=<user> still works);
# a plain "?=" would silently pick up $USERNAME from the host environment.
USERNAME :=

.DEFAULT_GOAL := help

.PHONY: help build up down restart rebuild logs logs-web logs-db ps shell bash migrate makemigrations createsuperuser changepassword users ensure-admin test check import-fuel clean

help: ## Show available targets
	@printf '%s\n' "FuelRoute development commands:" "" \
		"  make build            Build the web Docker image" \
		"  make up               Start all services in the background" \
		"  make down             Stop services (PostgreSQL volume is kept)" \
		"  make restart          Restart services" \
		"  make rebuild          Rebuild images and start services" \
		"  make logs             Follow logs for all services" \
		"  make logs-web         Follow Django (web) logs" \
		"  make logs-db          Follow PostgreSQL (db) logs" \
		"  make ps               Show container status" \
		"  make shell            Open the Django shell" \
		"  make bash             Open bash in the web container" \
		"  make migrate          Apply database migrations" \
		"  make makemigrations   Create new database migrations" \
		"  make createsuperuser  Create a new Django superuser (interactive)" \
		"  make changepassword USERNAME=<user>  Change an existing user's password (interactive)" \
		"  make users            List users (username, staff, superuser, active)" \
		"  make ensure-admin     Check that the 'admin' superuser exists" \
		"  make test             Run pytest in the web container" \
		"  make check            Run Django system checks" \
		"  make import-fuel      Import fuel CSV if the station table is empty" \
		"                      Use FORCE=1 to re-import/refresh prices explicitly" \
		"  make clean            Stop services and DELETE volumes (asks for confirmation)"

build: ## Build the web image
	$(COMPOSE) build $(WEB_SERVICE)

up: ## Start all services in the background
	$(COMPOSE) up -d

down: ## Stop services without deleting volumes
	$(COMPOSE) down

restart: ## Restart all services
	$(COMPOSE) restart

rebuild: ## Rebuild images and start services
	$(COMPOSE) up -d --build

logs: ## Follow logs for all services
	$(COMPOSE) logs -f

logs-web: ## Follow Django logs
	$(COMPOSE) logs -f $(WEB_SERVICE)

logs-db: ## Follow PostgreSQL logs
	$(COMPOSE) logs -f $(DB_SERVICE)

ps: ## Show container status
	$(COMPOSE) ps

shell: ## Open Django shell in the web container
	$(COMPOSE) exec $(WEB_SERVICE) python manage.py shell

bash: ## Open bash in the web container
	$(COMPOSE) exec $(WEB_SERVICE) bash

migrate: ## Apply database migrations
	$(COMPOSE) exec $(WEB_SERVICE) python manage.py migrate

makemigrations: ## Create new migrations
	$(COMPOSE) exec $(WEB_SERVICE) python manage.py makemigrations

createsuperuser: ## Create a new superuser interactively (never automatic)
	$(COMPOSE) exec $(WEB_SERVICE) python manage.py createsuperuser

changepassword: ## Change an existing user's password interactively (requires USERNAME=<user>)
	@if [ -z "$(USERNAME)" ]; then \
		echo "Usage: make changepassword USERNAME=<existing-user>  (e.g. USERNAME=admin)"; \
		exit 1; \
	fi
	$(COMPOSE) exec $(WEB_SERVICE) python manage.py changepassword "$(USERNAME)"

users: ## List users with staff/superuser/active flags (password hashes are never shown)
	$(COMPOSE) exec -T $(WEB_SERVICE) python manage.py shell -v 0 -c 'from django.contrib.auth import get_user_model; U = get_user_model(); print("username | staff | superuser | active"); [print(f"{u.username} | {u.is_staff} | {u.is_superuser} | {u.is_active}") for u in U.objects.order_by("username")]'

ensure-admin: ## Check that an active 'admin' superuser exists (never creates one)
	@exists=$$($(COMPOSE) exec -T $(WEB_SERVICE) python manage.py shell -c "from django.contrib.auth import get_user_model; print(int(get_user_model().objects.filter(username='admin', is_superuser=True, is_active=True).exists()))" | tail -n 1 | tr -d ' \r'); \
	if [ "$$exists" = "1" ]; then \
		echo "OK: active superuser 'admin' exists."; \
	else \
		echo "WARNING: no active superuser named 'admin' was found."; \
		echo "Create one explicitly with:  make createsuperuser   (enter username: admin)"; \
		echo "If a superuser with another name already exists, see it with:  make users"; \
		exit 1; \
	fi

test: ## Run the test suite in the web container
	$(COMPOSE) exec $(WEB_SERVICE) python -m pytest

check: ## Run Django system checks
	$(COMPOSE) exec $(WEB_SERVICE) python manage.py check

import-fuel: ## Import fuel CSV only when no stations are stored yet (FORCE=1 refreshes)
	@count=$$($(COMPOSE) exec -T $(WEB_SERVICE) python manage.py shell -c "from fuel_stations.models import FuelStation; print(FuelStation.objects.count())" | tail -n 1 | tr -d ' \r'); \
	if [ -z "$$count" ] || [ "$$count" = "0" ] || [ "$(FORCE)" = "1" ]; then \
		$(COMPOSE) exec $(WEB_SERVICE) python manage.py import_fuel_stations data/fuel-prices.csv; \
	else \
		echo "Fuel stations already imported ($$count records); skipping CSV import. Use 'make import-fuel FORCE=1' to refresh prices."; \
	fi

clean: ## Stop services and delete volumes, including PostgreSQL data (asks for confirmation)
	@printf '%s\n' "" "WARNING: 'make clean' will stop the containers and DELETE all Docker volumes," "including the PostgreSQL 'postgres_data' volume and all database data." "This action cannot be undone." ""; \
	printf "Type 'yes' to continue: "; read ans; \
	if [ "$$ans" = "yes" ]; then $(COMPOSE) down -v; else echo "Clean aborted; nothing was deleted."; fi
