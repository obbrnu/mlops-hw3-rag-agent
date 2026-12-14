.PHONY: up down seed health ps logs

up:
	docker compose up --build --wait

down:
	docker compose down

seed:
	docker compose run --rm --build seed

health:
	docker compose exec -T db sh -c 'psql -U "$$POSTGRES_USER" -d "$$POSTGRES_DB" -P pager=off -c "SELECT vector_dims(ARRAY[1, 2, 3]::vector);"'
	curl -fsS http://localhost:8001/health

ps:
	docker compose ps

logs:
	docker compose logs -f