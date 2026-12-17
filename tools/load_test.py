import asyncio
import json
import os
import tomllib

from hashlib import sha256
from pathlib import Path
from statistics import median
from time import perf_counter
from uuid import uuid4

import httpx

from nimbus.agent.llm import config
from nimbus.tracing import CONFIG_VERSION
from tools.evaluate import load_cases


CASE_IDS = [
    "dev-01",
    "dev-07",
    "dev-02",
    "dev-08",
    "dev-03",
    "dev-09",
    "dev-04",
    "dev-10",
    "dev-06",
    "dev-23",
]


async def measure_request(client, case):
    step = case["steps"][0]
    session_id = str(uuid4())
    token = os.environ[f"TOKEN_{step['user_id'].upper()}"]

    result = {
        "case_id": case["case_id"],
        "session_id": session_id,
        "request_id": None,
        "http_status": None,
        "ttft_ms": None,
        "duration_ms": None,
        "status": "failed",
        "error_code": "stream_interrupted",
    }

    started = perf_counter()

    try:
        async with client.stream(
            "POST",
            f"/sessions/{session_id}/messages",
            headers={ "Authorization": f"Bearer {token}" },
            json={ "question": step["text"] },
        ) as response:
            result["http_status"] = response.status_code
            result["request_id"] = response.headers.get("X-Request-ID")

            response.raise_for_status()

            async for line in response.aiter_lines():
                if not line.startswith("data:"):
                    continue

                event = json.loads(line.removeprefix("data:"))

                if event["type"] == "text":
                    if result["ttft_ms"] is None and event["text"].strip():
                        result["ttft_ms"] = round(
                            (perf_counter() - started) * 1000,
                            3,
                        )

                elif event["type"] == "error":
                    result["status"] = event["status"]
                    result["error_code"] = event["code"]
                    break

                elif event["type"] == "done":
                    if result["ttft_ms"] is None:
                        result["error_code"] = "empty_answer"
                    else:
                        result["status"] = event["status"]
                        result["error_code"] = None

    except (httpx.HTTPError, ValueError, KeyError) as error:
        result["status"] = "failed"
        result["error_code"] = type(error).__name__

    result["duration_ms"] = round((perf_counter() - started) * 1000, 3)

    return result


async def run_batch(client, cases, concurrency):
    semaphore = asyncio.Semaphore(concurrency)

    async def execute(case):
        async with semaphore:
            return await measure_request(client, case)

    return await asyncio.gather(
        *(execute(case) for case in cases),
    )


def calculate_metrics(requests):
    ttfts = [
        request["ttft_ms"]
        for request in requests
        if request["ttft_ms"] is not None
    ]

    durations = [request["duration_ms"] for request in requests]
    errors = sum(request["status"] != "completed" for request in requests)

    return {
        "requests": len(requests),
        "errors": errors,
        "error_rate": errors / len(requests),
        "median_ttft_ms": median(ttfts) if ttfts else None,
        "median_duration_ms": median(durations),
    }


async def main():
    with open("conf/evaluation/experiment.toml", "rb") as file:
        settings = tomllib.load(file)["baseline"]

    if float(os.environ["RETRIEVAL_MIN_SCORE"]) != settings["retrieval_min_score"]:
        raise RuntimeError("Baseline configuration mismatch")

    cases = load_cases("data/cases_dev.jsonl", CASE_IDS)
    output_path = Path("results/load_baseline.json")

    result = {
        "version": "baseline",
        "git_commit": os.environ["GIT_COMMIT"],
        "config_version": CONFIG_VERSION,
        "model": config["model"],
        "settings": settings,
        "corpus_hash": sha256(Path("data/knowledge.jsonl").read_bytes()).hexdigest(),
        "runs": [],
    }

    async with httpx.AsyncClient(
        base_url="http://127.0.0.1:8000",
        timeout=config["request_timeout_seconds"] + 10,
    ) as client:
        for concurrency in (1, 4):
            print(f"\nConcurrency: {concurrency}")

            warmup = await run_batch(client, cases[:4], concurrency)
            requests = await run_batch(client, cases, concurrency)
            metrics = calculate_metrics(requests)

            for request in requests:
                print(
                    request["case_id"],
                    request["status"],
                    f"ttft={request['ttft_ms']}ms",
                    f"duration={request['duration_ms']}ms",
                    request["error_code"] or "",
                )

            print(json.dumps(metrics, indent=4))

            result["runs"].append({
                "concurrency": concurrency,
                "warmup": warmup,
                "requests": requests,
                "metrics": metrics,
            })

    with output_path.open("x") as file:
        json.dump(result, file, ensure_ascii=False, indent=4)

    print("\nРезультаты сохранены:", output_path)


if __name__ == "__main__":
    asyncio.run(main())