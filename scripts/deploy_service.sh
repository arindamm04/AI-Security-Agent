#!/usr/bin/env bash
# Phase 8: point one ECS service at newly built images, wait until healthy, roll back if not.
# Usage: deploy_service.sh <service> <task-family> "<container>=<image> [<container>=<image> ...]"
set -euo pipefail
export AWS_REGION=${AWS_REGION:-ap-southeast-2}   # same region as terraform/main.tf and deploy.yml
SERVICE=$1; FAMILY=$2; IMAGES=$3
CLUSTER=${CLUSTER:-research-agent-cluster}

PREVIOUS=$(aws ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" \
  --query 'services[0].taskDefinition' --output text)

# Copy the current task definition, swap the image of each named container, register it as a new revision
NEW_DEF=$(aws ecs describe-task-definition --task-definition "$FAMILY" --query taskDefinition | IMAGES="$IMAGES" python3 -c '
import json, os, sys
td = json.load(sys.stdin)
images = dict(pair.split("=", 1) for pair in os.environ["IMAGES"].split())
for c in td["containerDefinitions"]:
    if c["name"] in images:
        c["image"] = images[c["name"]]
for key in ["taskDefinitionArn", "revision", "status", "requiresAttributes", "compatibilities",
            "registeredAt", "registeredBy"]:
    td.pop(key, None)
print(json.dumps(td))')
NEW_ARN=$(aws ecs register-task-definition --cli-input-json "$NEW_DEF" \
  --query taskDefinition.taskDefinitionArn --output text)

echo "Deploying $SERVICE -> $NEW_ARN"
aws ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --task-definition "$NEW_ARN" > /dev/null
if ! aws ecs wait services-stable --cluster "$CLUSTER" --services "$SERVICE"; then
  echo "::error::$SERVICE did not become healthy - rolling back to $PREVIOUS"
  aws ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --task-definition "$PREVIOUS" > /dev/null
  aws ecs wait services-stable --cluster "$CLUSTER" --services "$SERVICE"
  exit 1
fi
echo "$SERVICE is healthy"
