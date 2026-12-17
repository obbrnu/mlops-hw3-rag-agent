TEST_COMPOSE = docker compose -p nimbus-test -f docker-compose.yml -f compose.eval.yml


.PHONY: up down seed health ps logs embeddings llm test eval

up:
	docker compose up --build --wait

down:
	docker compose down

seed:
	docker compose run --rm --build seed

health:
	curl -fsS http://localhost:8000/health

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

llm: .models/qwen3-8b-q4_k_m.gguf
	echo "d98cdcbd03e17ce47681435b5150e34c1417f50b5c0019dd560e4882c5745785  $<" | shasum -a 256 -c -
	llama-server --model $< --alias qwen3-8b --port 8082 --reasoning off

test:
	$(TEST_COMPOSE) up --build --wait domain
	$(TEST_COMPOSE) run --rm --build --no-deps -T \
		-v "$(CURDIR)/tests:/app/tests:ro" \
		agent python -m unittest discover -s tests -v
	$(TEST_COMPOSE) down

eval:
	sh tools/run_eval.sh