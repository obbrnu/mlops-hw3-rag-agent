set -e

RESULTS_DIR=$(mktemp -d)
export RESULTS_DIR

export COMPOSE_FILE=docker-compose.yml:compose.eval.yml
export COMPOSE_PROJECT_NAME=nimbus-eval-$$

trap 'docker compose down --volumes' EXIT

docker compose up --build --wait agent
docker compose run --rm seed

docker compose exec -T -e GIT_COMMIT="$(git rev-parse HEAD)" agent sh -ec '
    python -m tools.evaluate baseline --eval
    python -m tools.evaluate candidate --eval
    python -m tools.load_test
'

echo "$RESULTS_DIR"