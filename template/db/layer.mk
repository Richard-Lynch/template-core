# managed by template-core: the db service's targets. The root Makefile includes every */layer.mk.
# A service has no toolchain and no gate, so this file feeds no composite: its verbs act on this
# checkout's Postgres (db/services.yaml), with python or without it. They run psql and pg_dump
# inside the db container itself (found by its compose labels through the host's docker socket),
# so the client always matches the server's version and the dev image needs no Postgres client.
# The migration runner's verbs (db-migrate, db-revision, db-downgrade, db-reset) are the runner's:
# a python app's are in python/sql.mk.
ifeq ($(IN_DEVCONTAINER),1)
# The user and database are db/services.yaml's (development only: not a secret).
DB_CONTAINER = "$$(docker ps --quiet --filter label=com.docker.compose.project=$$CHECKOUT_ID \
	--filter label=com.docker.compose.service=db)"
DB_LOGIN := --username app --dbname app

.PHONY: db-shell db-dump db-restore

db-shell: ## db: a psql shell on this checkout's database; or run something: [ARGS="--command='select 1'"]
	docker exec --interactive $$([ -t 0 ] && echo --tty) $(DB_CONTAINER) psql $(DB_LOGIN) $(ARGS)

db-dump: ## db: dump this checkout's database (pg_dump's custom format) to a file: FILE=logs/db.dump
	$(if $(value FILE),,$(error FILE is required, e.g. make db-dump FILE=logs/db.dump))
	docker exec $(DB_CONTAINER) pg_dump $(DB_LOGIN) --format custom > "$$DUMP_FILE"
db-dump: export DUMP_FILE := $(value FILE)

db-restore: ## db: restore a db-dump file into this checkout's database, replacing what it dumped: FILE=logs/db.dump
	$(if $(value FILE),,$(error FILE is required, e.g. make db-restore FILE=logs/db.dump))
	docker exec --interactive $(DB_CONTAINER) pg_restore $(DB_LOGIN) --clean --if-exists \
		--no-owner --single-transaction < "$$DUMP_FILE"
db-restore: export DUMP_FILE := $(value FILE)
endif
