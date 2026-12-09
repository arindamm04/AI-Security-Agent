#!/usr/bin/env bash
# Phase 8: stop paying for compute between demos. Data in RDS, S3 and ECR is kept.
# Still billed while "off": NAT gateway, ALB, ElastiCache, RDS storage (and AWS restarts a stopped
# RDS instance automatically after 7 days). For zero cost, run `terraform destroy` instead.
set -euo pipefail
export AWS_REGION=${AWS_REGION:-ap-southeast-2}   # same region as terraform/main.tf and deploy.yml
CLUSTER=research-agent-cluster
for svc in research-agent-app research-agent-worker research-agent-pyrit; do
  aws ecs update-service --cluster $CLUSTER --service $svc --desired-count 0 > /dev/null && echo "$svc -> 0 tasks"
done
# Auto-scaling would otherwise start tasks again
aws application-autoscaling register-scalable-target --service-namespace ecs --scalable-dimension ecs:service:DesiredCount \
  --resource-id service/$CLUSTER/research-agent-app --min-capacity 0 --max-capacity 0
aws application-autoscaling register-scalable-target --service-namespace ecs --scalable-dimension ecs:service:DesiredCount \
  --resource-id service/$CLUSTER/research-agent-worker --min-capacity 0 --max-capacity 0
aws rds stop-db-instance --db-instance-identifier research-agent-postgres > /dev/null && echo "RDS stopping"
