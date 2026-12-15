.PHONY: up down seed health ps logs embeddings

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

.models/bge-m3-q8_0.gguf:
	mkdir -p .models
	curl -fL https://huggingface.co/ggml-org/bge-m3-Q8_0-GGUF/resolve/9eba04c5d75ba5a1595e45de734d36bef4e5cb98/bge-m3-q8_0.gguf -o $@.part
	echo "aa473d51f451a22f0fcf39ba3330c14bed38a385712b1113440f69df4047a173  $@.part" | shasum -a 256 -c -
	mv $@.part $@

embeddings: .models/bge-m3-q8_0.gguf
	llama-server --model $< --embeddings --alias bge-m3 --port 8081