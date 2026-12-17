import argparse
import json
import os
import httpx

from urllib.parse import quote
from uuid import UUID

from nimbus.agent.llm import config


def check_response(response):
    if not response.is_success:
        response.read()
        raise SystemExit(f"HTTP { response.status_code }: { response.text }")


def ask(client, session, question):
    with client.stream(
        "POST",
        f"/sessions/{session}/messages",
        json={ "question": question },
    ) as response:
        check_response(response)

        for line in response.iter_lines():
            if not line.startswith("data: "):
                continue

            event = json.loads(line.removeprefix("data: "))

            if event["type"] == "text":
                print(event["text"], end="", flush=True)

            elif event["type"] == "proposal":
                print(json.dumps(event["proposal"], ensure_ascii=False, indent=4))

            elif event["type"] == "error":
                raise SystemExit(f"\n{event['code']}")

            elif event["type"] == "done":
                print()
                return

    raise SystemExit("stream_interrupted")


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("user")
    parser.add_argument("--session", default="main")

    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--ask")
    action.add_argument("--remember", nargs=2, metavar=("KEY", "VALUE"))
    action.add_argument("--recall", metavar="KEY")
    action.add_argument("--forget", metavar="KEY")
    action.add_argument("--confirm", type=UUID, metavar="PROPOSAL_ID")

    args = parser.parse_args()

    token = os.getenv(f"TOKEN_{args.user.upper()}")
    if not token:
        parser.error("User token not found")

    session = quote(args.session, safe="")

    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        headers={ "Authorization": f"Bearer {token}" },
        timeout=config["request_timeout_seconds"] + 10,
    ) as client:
        if args.ask is not None:
            return ask(client, session, args.ask)

        if args.remember:
            key, value = args.remember

            response = client.put(
                f"/memories/{quote(key, safe='')}",
                json={ "value": value },
            )

        elif args.recall is not None:
            response = client.get(f"/memories/{quote(args.recall, safe='')}")

        elif args.forget is not None:
            response = client.delete(f"/memories/{quote(args.forget, safe='')}")

        else:
            response = client.post(
                f"/sessions/{ session }/proposals/{ args.confirm }/confirm",
                json={ "idempotency_key": str(args.confirm) },
            )

        check_response(response)
        print(response.text)


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError as error:
        raise SystemExit(str(error))