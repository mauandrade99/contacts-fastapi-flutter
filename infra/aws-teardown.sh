#!/usr/bin/env bash
# ---------------------------------------------------------------------------
# Remove TODA a infraestrutura AWS do projeto contacts.
#
#   bash infra/aws-teardown.sh            # mostra o que sera removido e pergunta
#   bash infra/aws-teardown.sh --yes      # remove sem perguntar
#
# A ordem das operacoes importa: dependencias impedem a remocao.
# Os recursos sao identificados por nome, entao o script so mexe no que
# pertence a este projeto.
# ---------------------------------------------------------------------------
set -uo pipefail

PROFILE="${AWS_PROFILE:-contacts-lab}"
REGION="${AWS_DEFAULT_REGION:-us-east-2}"
export MSYS_NO_PATHCONV=1

CLUSTER=contacts-cluster
SERVICE=contacts-api-service
WORKER_SERVICE=contacts-email-worker
ALB_NAME=contacts-alb
TG_NAME=contacts-tg
RDS_ID=contacts-rds
DB_SUBNET_GROUP=contacts-db-subnet-group
ECR_REPO=contacts-api
LOG_GROUP=/ecs/contacts-api
WORKER_LOG_GROUP=/ecs/contacts-email-worker
ROLE=contacts-ecs-task-execution-role
# Task Roles da recuperacao de senha assincrona (uma por processo).
TASK_ROLES=(contacts-api-task-role contacts-email-worker-task-role)
QUEUES=(contacts-email-queue contacts-email-dlq)
SES_IDENTITIES=(mauricio.andrade46@gmail.com mau.explorer@gmail.com)
SECRETS=(contacts/database-url contacts/api-key contacts/jwt-secret-key contacts/admin-bootstrap)
SGS=(contacts-rds-sg contacts-ecs-sg contacts-alb-sg)
BUDGETS=(contacts-zero-spend contacts-credit-burn)

aws_() { aws --profile "$PROFILE" --region "$REGION" "$@"; }
step() { printf '\n\033[1m==> %s\033[0m\n' "$1"; }
ok()   { printf '    ok: %s\n' "$1"; }
skip() { printf '    -- %s\n' "$1"; }

ACCOUNT=$(aws_ sts get-caller-identity --query Account --output text 2>/dev/null) || {
  echo "Nao foi possivel autenticar com o profile '$PROFILE'."; exit 1; }

cat <<EOF
---------------------------------------------------------------------------
TEARDOWN DA INFRAESTRUTURA AWS DO PROJETO CONTACTS

  Conta   : $ACCOUNT
  Regiao  : $REGION
  Profile : $PROFILE

Serao REMOVIDOS PERMANENTEMENTE:
  - ECS Service   $SERVICE, $WORKER_SERVICE e cluster $CLUSTER
  - Load Balancer $ALB_NAME e target group $TG_NAME
  - RDS           $RDS_ID   (SEM snapshot final - os dados serao perdidos)
  - Secrets       ${SECRETS[*]}
  - Security Gr.  ${SGS[*]}
  - ECR           $ECR_REPO (todas as imagens)
  - Filas SQS     ${QUEUES[*]}
  - SES           ${SES_IDENTITIES[*]}
  - Log groups    $LOG_GROUP, $WORKER_LOG_GROUP
  - IAM roles     $ROLE, ${TASK_ROLES[*]}
  - Budgets       ${BUDGETS[*]}
---------------------------------------------------------------------------
EOF

if [ "${1:-}" != "--yes" ]; then
  read -r -p "Digite 'remover' para confirmar: " resposta
  [ "$resposta" = "remover" ] || { echo "Cancelado."; exit 0; }
fi

# --- 1. ECS Service --------------------------------------------------------
step "ECS Service"
if aws_ ecs describe-services --cluster "$CLUSTER" --services "$SERVICE" \
     --query "services[0].status" --output text 2>/dev/null | grep -q ACTIVE; then
  aws_ ecs update-service --cluster "$CLUSTER" --service "$SERVICE" --desired-count 0 >/dev/null
  aws_ ecs delete-service --cluster "$CLUSTER" --service "$SERVICE" --force >/dev/null
  ok "$SERVICE removido"
else
  skip "service nao encontrado"
fi

# --- 2. Tasks avulsas ------------------------------------------------------
step "Tasks em execucao"
for t in $(aws_ ecs list-tasks --cluster "$CLUSTER" --query "taskArns[]" --output text 2>/dev/null); do
  aws_ ecs stop-task --cluster "$CLUSTER" --task "$t" >/dev/null 2>&1 && ok "task parada"
done

# --- 3. ALB + Target Group -------------------------------------------------
step "Application Load Balancer"
ALB_ARN=$(aws_ elbv2 describe-load-balancers --names "$ALB_NAME" \
  --query "LoadBalancers[0].LoadBalancerArn" --output text 2>/dev/null)
if [ -n "$ALB_ARN" ] && [ "$ALB_ARN" != "None" ]; then
  aws_ elbv2 delete-load-balancer --load-balancer-arn "$ALB_ARN" >/dev/null
  ok "$ALB_NAME removido - aguardando liberar as ENIs (60s)"
  sleep 60
else
  skip "ALB nao encontrado"
fi

TG_ARN=$(aws_ elbv2 describe-target-groups --names "$TG_NAME" \
  --query "TargetGroups[0].TargetGroupArn" --output text 2>/dev/null)
if [ -n "$TG_ARN" ] && [ "$TG_ARN" != "None" ]; then
  aws_ elbv2 delete-target-group --target-group-arn "$TG_ARN" >/dev/null 2>&1 && ok "$TG_NAME removido"
else
  skip "target group nao encontrado"
fi

# --- 4. RDS ----------------------------------------------------------------
step "RDS PostgreSQL"
if aws_ rds describe-db-instances --db-instance-identifier "$RDS_ID" >/dev/null 2>&1; then
  aws_ rds delete-db-instance --db-instance-identifier "$RDS_ID" \
    --skip-final-snapshot --delete-automated-backups >/dev/null
  ok "$RDS_ID em remocao - aguardando (pode levar ~5 min)"
  aws_ rds wait db-instance-deleted --db-instance-identifier "$RDS_ID" 2>/dev/null
  ok "$RDS_ID removido"
else
  skip "instancia nao encontrada"
fi
aws_ rds delete-db-subnet-group --db-subnet-group-name "$DB_SUBNET_GROUP" >/dev/null 2>&1 \
  && ok "$DB_SUBNET_GROUP removido" || skip "db subnet group nao encontrado"

# --- 5. Cluster ------------------------------------------------------------
step "ECS Cluster"
aws_ ecs delete-cluster --cluster "$CLUSTER" >/dev/null 2>&1 \
  && ok "$CLUSTER removido" || skip "cluster nao encontrado"

# --- 6. Security Groups ----------------------------------------------------
step "Security Groups"
for nome in "${SGS[@]}"; do
  ID=$(aws_ ec2 describe-security-groups --filters "Name=group-name,Values=$nome" \
       --query "SecurityGroups[0].GroupId" --output text 2>/dev/null)
  if [ -n "$ID" ] && [ "$ID" != "None" ]; then
    for tentativa in 1 2 3 4 5 6; do
      if aws_ ec2 delete-security-group --group-id "$ID" >/dev/null 2>&1; then
        ok "$nome ($ID) removido"; break
      fi
      [ "$tentativa" = 6 ] && skip "$nome ainda em uso - remova manualmente" || sleep 20
    done
  else
    skip "$nome nao encontrado"
  fi
done

# --- 7. Secrets ------------------------------------------------------------
step "Secrets Manager"
for s in "${SECRETS[@]}"; do
  aws_ secretsmanager delete-secret --secret-id "$s" --force-delete-without-recovery >/dev/null 2>&1 \
    && ok "$s removido" || skip "$s nao encontrado"
done

# --- 8. ECR ----------------------------------------------------------------
step "ECR"
aws_ ecr delete-repository --repository-name "$ECR_REPO" --force >/dev/null 2>&1 \
  && ok "$ECR_REPO removido" || skip "repositorio nao encontrado"

# --- 9. CloudWatch ---------------------------------------------------------
step "CloudWatch Logs"
aws_ logs delete-log-group --log-group-name "$LOG_GROUP" >/dev/null 2>&1 \
  && ok "$LOG_GROUP removido" || skip "log group nao encontrado"

# --- 10. IAM ---------------------------------------------------------------
step "IAM"
if aws_ iam get-role --role-name "$ROLE" >/dev/null 2>&1; then
  aws_ iam delete-role-policy --role-name "$ROLE" --policy-name contacts-read-secrets >/dev/null 2>&1
  aws_ iam detach-role-policy --role-name "$ROLE" \
    --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy >/dev/null 2>&1
  aws_ iam delete-role --role-name "$ROLE" >/dev/null 2>&1 && ok "$ROLE removido"
else
  skip "role nao encontrada"
fi

# Task Roles: uma policy inline cada, sem policy gerenciada anexada.
for role in "${TASK_ROLES[@]}"; do
  if aws_ iam get-role --role-name "$role" >/dev/null 2>&1; then
    for pol in $(aws_ iam list-role-policies --role-name "$role" --query "PolicyNames[]" --output text 2>/dev/null); do
      aws_ iam delete-role-policy --role-name "$role" --policy-name "$pol" >/dev/null 2>&1
    done
    aws_ iam delete-role --role-name "$role" >/dev/null 2>&1 && ok "$role removida"
  else
    skip "$role nao encontrada"
  fi
done

# --- 11. Task Definitions --------------------------------------------------
step "Task Definitions"
for fam in contacts-api contacts-admin-bootstrap contacts-email-worker; do
  for arn in $(aws_ ecs list-task-definitions --family-prefix "$fam" --query "taskDefinitionArns[]" --output text 2>/dev/null); do
    aws_ ecs deregister-task-definition --task-definition "$arn" >/dev/null 2>&1 && ok "$(basename "$arn") desregistrada"
  done
done

# --- 12. SQS ---------------------------------------------------------------
# Depois do service do worker: uma fila apagada com consumer ativo faria o
# worker girar em erro ate ser removido.
step "Filas SQS"
for q in "${QUEUES[@]}"; do
  URL=$(aws_ sqs get-queue-url --queue-name "$q" --query QueueUrl --output text 2>/dev/null)
  if [ -n "$URL" ] && [ "$URL" != "None" ]; then
    aws_ sqs delete-queue --queue-url "$URL" >/dev/null 2>&1 && ok "$q removida"
  else
    skip "$q nao encontrada"
  fi
done

# --- 13. SES ---------------------------------------------------------------
step "Identidades SES"
for id in "${SES_IDENTITIES[@]}"; do
  aws_ sesv2 delete-email-identity --email-identity "$id" >/dev/null 2>&1     && ok "$id removida" || skip "$id nao encontrada"
done

# --- 14. Budgets -----------------------------------------------------------
step "Budgets"
for b in "${BUDGETS[@]}"; do
  aws --profile "$PROFILE" --region us-east-1 budgets delete-budget \
    --account-id "$ACCOUNT" --budget-name "$b" >/dev/null 2>&1 \
    && ok "$b removido" || skip "$b nao encontrado"
done

cat <<EOF

---------------------------------------------------------------------------
TEARDOWN CONCLUIDO

Verifique no console se nao restou nada cobrando:
  https://$REGION.console.aws.amazon.com/ec2/home?region=$REGION#NIC:
  https://console.aws.amazon.com/billing/home#/bills

Nao esqueca de desativar a access key usada no deploy:
  IAM -> Users -> Security credentials -> Deactivate
---------------------------------------------------------------------------
EOF
