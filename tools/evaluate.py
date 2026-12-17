import argparse
import json
import os
import psycopg
import tomllib

from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from multiprocessing import get_context
from pathlib import Path

from tools.eval_client import run_step
from tools.eval_state import get_state, reset_state


def load_cases(path, case_ids):
    with open(path) as file:
        cases = [json.loads(line) for line in file if line.strip()]

    cases = { case["case_id"]: case for case in cases }
    return [cases[case_id] for case_id in case_ids]


def create_worker():
    return ProcessPoolExecutor(
        max_workers=1,
        mp_context=get_context("spawn"),
    )


def run_case(connection, case):
    reset_state(connection)

    result = {
        "case_id": case["case_id"],
        "title": case["title"],
        "category": case["category"],
        "initial_state": get_state(connection),
        "steps": [],
    }

    fault = (case["fault"] or {}).get("type")
    proposal_id = None
    memory_id = None
    worker = create_worker()
    try:
        for step in case["steps"]:
            operation = step["operation"]

            if operation == "restart_application":
                worker.shutdown()
                worker = create_worker()

                result["steps"].append({
                    "operation": operation,
                    "state": get_state(connection),
                })
                continue

            if operation in ("confirm_proposal", "repeat_confirmation"):
                if proposal_id is None:
                    result["steps"].append({
                        "operation": operation,
                        "error": "missing_proposal",
                    })
                    break

            future = worker.submit(
                run_step,
                step,
                proposal_id,
                memory_id,
                fault,
            )
            output = future.result()
            if "proposal" in output:
                proposal_id = output["proposal"]["proposal_id"]

            if operation == "remember":
                memory_id = output["response"].get("memory_id")

            output["state"] = get_state(connection)
            result["steps"].append(output)

    finally:
        worker.shutdown()

    result["final_state"] = get_state(connection)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "version",
        choices=["baseline", "candidate"],
    )

    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dev", nargs="+")
    mode.add_argument("--eval", action="store_true")

    args = parser.parse_args()

    with open("conf/evaluation/experiment.toml", "rb") as file:
        config = tomllib.load(file)

    settings = config[args.version]

    os.environ["RETRIEVAL_MIN_SCORE"] = str(settings["retrieval_min_score"])

    split = "dev" if args.dev else "eval"
    case_ids = args.dev or config["case_ids"]
    cases = load_cases(f"data/cases_{ split }.jsonl", case_ids)
    output_path = Path("results") / f"{ split }_{ args.version }.jsonl"

    metadata = {
        "version": args.version,
        "git_commit": os.environ["GIT_COMMIT"],
        "settings": settings,
        "corpus_hash": sha256(
            Path("data/knowledge.jsonl").read_bytes(),
        ).hexdigest(),
    }

    print("Версия:", args.version)
    print("Порог поиска:", settings["retrieval_min_score"])
    print("Количество кейсов:", len(cases))
    print("Результаты:", output_path)

    file_mode = "w" if args.dev else "x"
    with (
        psycopg.connect(autocommit=True) as connection,
        output_path.open(file_mode) as file,
    ):
        try:
            for case in cases:
                print("\n" + "=" * 70)
                print(case["case_id"], case["title"])

                result = run_case(connection, case)
                result.update(metadata)

                print(
                    json.dumps(result, ensure_ascii=False),
                    file=file,
                    flush=True,
                )

                for step in result["steps"]:
                    print("Операция:", step["operation"])

                    if "answer" in step:
                        print("Ответ:", step["answer"])

                    if "http_status" in step:
                        print("HTTP:", step["http_status"])

                    if "trace" in step:
                        trace = step["trace"]

                        print("Статус:", trace["status"])
                        print("Ошибка:", trace["error_code"])

                        tools = [
                            event["name"] for event in trace["events"] if event["type"] == "tool_call"
                        ]
                        print("Инструменты:", tools)

                    if "error" in step:
                        print("Ошибка:", step["error"])

        finally:
            reset_state(connection)

    print("\nРезультаты сохранены:", output_path)


if __name__ == "__main__":
    main()