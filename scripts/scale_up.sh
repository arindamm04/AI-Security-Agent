#!/usr/bin/env bash
# Phase 8: bring everything back before a demo (RDS takes ~5 minutes to start).
set -euo pipefail
export AWS_REGION=${AWS_REGION:-ap-southeast-2}   # same region as terraform/main.tf and deploy.yml
CLUSTER=research-agent-cluster
aws rds start-db-instance --db-instance-identifier research-agent-postgres > /dev/null && echo "RDS starting"
aws rds wait db-instance-available --db-instance-identifier research-agent-postgres
aws application-autoscaling register-scalable-target --service-namespace ecs --scalable-dimension ecs:service:DesiredCount \
  --resource-id service/$CLUSTER/research-agent-app --min-capacity 1 --max-capacity 5
aws application-autoscaling register-scalable-target --service-namespace ecs --scalable-dimension ecs:service:DesiredCount \
  --resource-id service/$CLUSTER/research-agent-worker --min-capacity 1 --max-capacity 4
for svc in research-agent-app research-agent-worker research-agent-pyrit; do
  aws ecs update-service --cluster $CLUSTER --service $svc --desired-count 1 > /dev/null && echo "$svc -> 1 task"
done
