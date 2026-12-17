# NimbusDesk

Агент технической поддержки с RAG, памятью, вызовом инструментов и потоковой генерацией ответов через SSE.

Стек: FastAPI, PostgreSQL, pgvector, llama.cpp, Qwen3-8B, BGE-M3.


## Запуск

Необходимы Docker Compose, uv, Make и llama.cpp.

```bash
git clone https://github.com/obbrnu/mlops-hw3-rag-agent.git
cd mlops-hw3-rag-agent

uv sync --locked
cp .env.example .env
```

Заполнить пустые значения в `.env` уникальными случайными строками.

Скачивание `Qwen3-8B` (необходимо):

```bash
mkdir -p .models

curl -fL -C - \
    https://huggingface.co/Qwen/Qwen3-8B-GGUF/resolve/6a569868d07d3bd59e8b97fb001bf8c0b254bb20/Qwen3-8B-Q4_K_M.gguf \
    -o .models/qwen3-8b-q4_k_m.gguf
```

Запускать модели необходимо в отдельных терминалах. BGE-M3 скачивается автоматически.

```bash
make embeddings
make llm
```

После загрузки моделей можно запустить приложение.

```bash
make up
make seed
make health
```

- Agent API — http://localhost:8000/docs
- Domain API — http://localhost:8001/docs


## CLI

```bash
nimbus() {
    uv run --env-file .env python -m tools.cli "$@"
}

nimbus alice --ask "Какой у меня тариф?"
nimbus alice --ask "Сколько дней хранится корзина на Team?"

nimbus alice --remember client_os "Linux"
nimbus alice --session new --ask "Какую ОС я использую?"
nimbus alice --forget client_os

nimbus alice --ask "Подготовь обращение о медленной загрузке файлов"
```

Для создания обращения подтвердить полученный `proposal_id`.

```bash
nimbus alice --confirm <proposal_id>
```

Повторное подтверждение возвращает прежний `ticket_id`.


## Тесты

```bash
uv run python tools/validate_data.py
make test
```

Тесты проверяют доступ, подтверждение, память и повтор записи после потери ответа.


## Оценка

- Конфигурация эксперимента - `conf/evaluation/experiment.toml`
- Результаты и трассы - `results/`
- Команды запуска и сравнение версий - [отчёт](reports/REPORT.md)


## Остановка

```bash
make down
```