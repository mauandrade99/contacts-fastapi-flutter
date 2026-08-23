# Deploy na AWS — ECS Fargate + RDS PostgreSQL

Registro completo do deploy do backend na AWS: arquitetura, decisões, comandos
executados, problemas encontrados e como derrubar tudo.

O código da aplicação **não foi reescrito** para o deploy. A mesma imagem Docker
roda local e na AWS — a diferença está inteiramente em variáveis de ambiente.

---

## Índice

- [Arquitetura implementada](#arquitetura-implementada)
- [Inventário de recursos](#inventário-de-recursos)
- [Decisões e trade-offs](#decisões-e-trade-offs)
- [LAB x PRODUÇÃO](#lab-x-produção)
- [Passo a passo executado](#passo-a-passo-executado)
- [Problemas encontrados](#problemas-encontrados)
- [Operação do dia a dia](#operação-do-dia-a-dia)
- [Custos](#custos)
- [Teardown](#teardown)
- [Próximos passos](#próximos-passos)

---

## Arquitetura implementada

```text
                            Internet
                               │
                               │  HTTP :80
                               ▼
                  ┌────────────────────────────┐
                  │   Application Load Balancer │
                  │       contacts-alb          │
                  │   3 subnets públicas (a/b/c)│
                  │   SG: contacts-alb-sg       │
                  └────────────┬───────────────┘
                               │  HTTP :8000
                               │  Target Group contacts-tg (target-type: ip)
                               │  Health check: GET /health
                               ▼
                  ┌────────────────────────────┐
                  │     ECS Fargate             │
                  │     contacts-cluster        │
                  │     contacts-api-service    │
                  │     1 task · 0.25 vCPU/0.5GB│
                  │     SG: contacts-ecs-sg     │
                  └────────────┬───────────────┘
                               │  TCP :5432
                               ▼
                  ┌────────────────────────────┐
                  │   RDS PostgreSQL 16.15      │
                  │   contacts-rds              │
                  │   db.t4g.micro · 20GB · 1AZ │
                  │   SG: contacts-rds-sg       │
                  │   PubliclyAccessible: false │
                  └────────────────────────────┘

  ECR ──────────────► ECS      789223369152.dkr.ecr.us-east-2.amazonaws.com/contacts-api
  Secrets Manager ──► ECS      DATABASE_URL · API_KEY · JWT_SECRET_KEY
  ECS ──────────────► CloudWatch Logs   /ecs/contacts-api
```

Toda a infraestrutura está em **us-east-2 (Ohio)**, exceto AWS Budgets, que é um
serviço global consultado via endpoint `us-east-1`.

### Cadeia de segurança de rede

O ponto central do desenho: **cada camada só aceita tráfego da camada anterior**,
por referência de Security Group — não por CIDR.

```text
0.0.0.0/0  ──:80──►  contacts-alb-sg
                          │
                          └──:8000──►  contacts-ecs-sg
                                            │
                                            └──:5432──►  contacts-rds-sg
```

Nem a porta 8000 nem a 5432 estão abertas para a Internet. O RDS tem
`PubliclyAccessible=false`, portanto não recebe IP público e só é alcançável de
dentro da VPC.

---

## Inventário de recursos

| Recurso | Nome / Identificador | Observação |
| --- | --- | --- |
| Conta AWS | `789223369152` | usuário IAM `mauricio.andrade46` (não-root) |
| Região | `us-east-2` | todos os recursos |
| VPC | `vpc-07414c760ef25b39b` | VPC default (172.31.0.0/16) |
| Subnets | `subnet-088808997aa3853d2` (2a), `subnet-0fe156680b53c73ff` (2b), `subnet-07452bf60650d814d` (2c) | públicas |
| ECR | `contacts-api` | scan on push habilitado, tags mutáveis |
| SG do ALB | `contacts-alb-sg` / `sg-0c27181a13ea4d1d5` | entrada :80 de `0.0.0.0/0` |
| SG do ECS | `contacts-ecs-sg` / `sg-09ed1730f50f1571f` | entrada :8000 apenas do SG do ALB |
| SG do RDS | `contacts-rds-sg` / `sg-0b12853559dfac55a` | entrada :5432 apenas do SG do ECS |
| DB subnet group | `contacts-db-subnet-group` | 3 subnets |
| RDS | `contacts-rds` | PostgreSQL 16.15, `db.t4g.micro`, 20 GB gp2, Single-AZ, criptografado |
| Endpoint do RDS | `contacts-rds.cp4ssak4a2fg.us-east-2.rds.amazonaws.com:5432` | privado |
| Secrets | `contacts/database-url`, `contacts/api-key`, `contacts/jwt-secret-key` | + `contacts/admin-bootstrap` (temporário) |
| IAM role | `contacts-ecs-task-execution-role` | `AmazonECSTaskExecutionRolePolicy` + policy inline `contacts-read-secrets` |
| Log group | `/ecs/contacts-api` | retenção de 7 dias |
| ECS cluster | `contacts-cluster` | capacity providers FARGATE e FARGATE_SPOT |
| Task Definition | `contacts-api:2` | 256 CPU / 512 MB, X86_64 |
| Task Definition (bootstrap) | `contacts-admin-bootstrap:1` | usada para tarefas one-off |
| ECS Service | `contacts-api-service` | desired count = 1 |
| ALB | `contacts-alb` | internet-facing |
| **DNS do ALB** | **`contacts-alb-1816703704.us-east-2.elb.amazonaws.com`** | endpoint público da API |
| Target Group | `contacts-tg` | target-type `ip`, health check `/health` |
| Budgets | `contacts-zero-spend`, `contacts-credit-burn` | alertas por e-mail |

---

## Decisões e trade-offs

### 1. Fargate, não EC2

O cluster usa apenas capacity providers `FARGATE` / `FARGATE_SPOT`. Nenhuma
instância EC2 é criada ou gerenciada. Para um CRUD com uma task, o custo de
operar EC2 (patching, AMI, autoscaling group) não se paga.

### 2. Tasks em subnet pública, sem NAT Gateway

Esta é a decisão de arquitetura mais relevante — e a que mais economiza.

Uma task Fargate precisa de saída para a Internet para puxar a imagem do ECR e
ler o Secrets Manager. Há três caminhos:

| Opção | Custo/mês | Escolhida |
| --- | --- | --- |
| Subnet pública + IP público, SG restrito ao ALB | ~US$ 3,65 (IPv4) | ✅ |
| Subnet privada + NAT Gateway | ~US$ 33 + tráfego | ❌ |
| Subnet privada + VPC Endpoints (ECR, S3, Logs, Secrets) | ~US$ 29 (4 endpoints) | ❌ |

A task tem IP público, mas **não é alcançável da Internet**: o
`contacts-ecs-sg` só aceita conexões na porta 8000 vindas do
`contacts-alb-sg`. O IP público serve apenas para tráfego de *saída*.

Para produção real, a opção com NAT Gateway é a correta — veja
[LAB x PRODUÇÃO](#lab-x-produção).

### 3. `db.t4g.micro` Single-AZ

Menor classe disponível, ARM (Graviton), sem réplica. Multi-AZ dobraria o custo
da instância e não agrega nada a um laboratório. Enhanced Monitoring e
Performance Insights ficaram desligados — ambos cobram à parte.

### 4. Segredos no Secrets Manager, resto na Task Definition

Conforme a separação pedida:

| Onde | O quê |
| --- | --- |
| `secrets` (Secrets Manager) | `DATABASE_URL`, `API_KEY`, `JWT_SECRET_KEY` |
| `environment` (texto na Task Definition) | `APP_ENV`, `JWT_ALGORITHM`, `JWT_EXPIRE_MINUTES`, `CORS_ORIGINS`, `LOG_LEVEL`, `LOG_JSON`, `RUN_MIGRATIONS` |

O ECS injeta os secrets como variáveis de ambiente no container em tempo de
execução. **Nenhum valor sensível aparece na Task Definition**, que é legível por
qualquer um com `ecs:DescribeTaskDefinition`.

A aplicação não precisou de nenhuma alteração: ela já lia tudo de variáveis de
ambiente via Pydantic Settings.

### 5. Execution Role com least privilege

`contacts-ecs-task-execution-role` recebeu:

- a policy gerenciada `AmazonECSTaskExecutionRolePolicy` (pull do ECR + escrita
  no CloudWatch Logs);
- uma policy inline restrita a **apenas os secrets do projeto**:

```json
{
  "Effect": "Allow",
  "Action": "secretsmanager:GetSecretValue",
  "Resource": "arn:aws:secretsmanager:us-east-2:789223369152:secret:contacts/*"
}
```

**Não foi criada Task Role.** A aplicação não consome nenhum serviço AWS via
SDK — ela só fala com o PostgreSQL. Criar uma Task Role vazia seria ruído.

### 6. Versionamento de imagem por commit

Cada build gera duas tags: `latest` e o SHA curto do commit
(ex.: `1795d8d`). A **Task Definition sempre referencia o SHA**, nunca `latest`.

Isso importa por dois motivos: rollback vira "aponte para a revisão anterior da
Task Definition", e você sempre sabe exatamente qual commit está rodando. Com
`latest` na Task Definition, um `force-new-deployment` poderia trocar o código
sem nenhum registro de qual versão subiu.

### 7. Migrations no entrypoint, com escape hatch

O `entrypoint.sh` roda `alembic upgrade head` antes de subir o Uvicorn. Com
`desired-count=1` não há concorrência, e a migration fica atrelada ao deploy —
que é o comportamento desejado para um laboratório.

Para o caso de múltiplas tasks, foi adicionada a variável `RUN_MIGRATIONS`
(default `true`). Com `RUN_MIGRATIONS=false` no Service, as migrations passam a
ser executadas por uma task dedicada:

```bash
aws ecs run-task --cluster contacts-cluster \
  --task-definition contacts-admin-bootstrap:1 --launch-type FARGATE --count 1 \
  --overrides '{"containerOverrides":[{"name":"contacts-admin-bootstrap","command":["-m","alembic","upgrade","head"]}]}' \
  --network-configuration "awsvpcConfiguration={subnets=[subnet-088808997aa3853d2],securityGroups=[sg-09ed1730f50f1571f],assignPublicIp=ENABLED}"
```

### 8. Usuário admin via task one-off com secret temporário

`containerOverrides` do ECS aceita `command` e `environment`, **mas não
`secrets`**. Passar a senha via `environment` no `run-task` a exporia nos
parâmetros da chamada de API (visível no CloudTrail).

A solução: uma Task Definition dedicada (`contacts-admin-bootstrap`) que lê as
credenciais de um secret temporário usando a sintaxe de chave JSON do Secrets
Manager:

```json
{ "name": "ADMIN_PASSWORD", "valueFrom": "arn:...:secret:contacts/admin-bootstrap-XXXX:password::" }
```

A senha foi gerada e enviada direto ao Secrets Manager, sem passar por terminal
nem por arquivo em disco. O secret deve ser apagado depois do uso.

---

## LAB x PRODUÇÃO

O que foi implementado é **adequado a laboratório**. As diferenças para uma
implantação de produção:

| Aspecto | Este laboratório | Produção |
| --- | --- | --- |
| Rede das tasks | subnet pública + IP público, SG restrito | subnet privada + NAT Gateway ou VPC Endpoints |
| VPC | VPC default | VPC dedicada, subnets public/app/data separadas |
| Protocolo | HTTP :80 | HTTPS :443 com ACM + redirect 80→443 |
| Tasks | 1 | ≥2 em AZs distintas, com Service Auto Scaling |
| RDS | Single-AZ, backup 1 dia | Multi-AZ, backup 7–35 dias, deletion protection |
| Segredos | criados manualmente | rotação automática do Secrets Manager |
| Migrations | no entrypoint | task dedicada no pipeline, antes do deploy |
| CORS | origem localhost do dev | domínio real do frontend |
| Observabilidade | logs no CloudWatch | + Container Insights, alarmes, tracing |
| Deploy | manual | CI/CD com OIDC (sem chave estática) |
| Deletion protection | desligada | ligada em RDS e ALB |

---

## Passo a passo executado

Ordem seguida, com os comandos essenciais. `--profile contacts-lab` e
`--region us-east-2` omitidos por brevidade.

### 1. Identidade e região

```bash
aws sts get-caller-identity
# → arn:aws:iam::789223369152:user/mauricio.andrade46
```

Usuário IAM com `PowerUserAccess` + `IAMFullAccess`. **A conta root não foi
usada.** `PowerUserAccess` sozinho não bastaria: ele bloqueia IAM, e a criação
da execution role exige `iam:CreateRole` e `iam:PassRole`.

### 2. Budgets (antes de qualquer recurso pago)

```bash
aws budgets create-budget --account-id 789223369152 --region us-east-1 \
  --budget file://budget.json --notifications-with-subscribers file://notifications.json
```

Dois budgets, e a diferença entre eles importa:

| Budget | `IncludeCredit` | O que mede |
| --- | --- | --- |
| `contacts-zero-spend` (US$ 0,01) | `true` | dinheiro **real** cobrado, já descontados os créditos |
| `contacts-credit-burn` (US$ 60) | `false` | consumo **bruto**, para acompanhar a queima dos créditos |

### 3. ECR e push da imagem

```bash
aws ecr create-repository --repository-name contacts-api \
  --image-scanning-configuration scanOnPush=true \
  --encryption-configuration encryptionType=AES256

aws ecr get-login-password | docker login --username AWS \
  --password-stdin 789223369152.dkr.ecr.us-east-2.amazonaws.com

GIT_SHA=$(git rev-parse --short HEAD)
docker build --platform linux/amd64 -t contacts-api:latest -t contacts-api:$GIT_SHA backend/
docker tag contacts-api:$GIT_SHA 789223369152.dkr.ecr.us-east-2.amazonaws.com/contacts-api:$GIT_SHA
docker push 789223369152.dkr.ecr.us-east-2.amazonaws.com/contacts-api:$GIT_SHA
```

`--platform linux/amd64` é obrigatório: a Task Definition declara
`cpuArchitecture: X86_64`. Uma imagem ARM falharia no start com
`exec format error`.

### 4. Security Groups

```bash
aws ec2 create-security-group --group-name contacts-alb-sg --vpc-id vpc-07414c760ef25b39b ...

aws ec2 authorize-security-group-ingress --group-id $ALB_SG \
  --ip-permissions 'IpProtocol=tcp,FromPort=80,ToPort=80,IpRanges=[{CidrIp=0.0.0.0/0}]'

aws ec2 authorize-security-group-ingress --group-id $ECS_SG \
  --ip-permissions "IpProtocol=tcp,FromPort=8000,ToPort=8000,UserIdGroupPairs=[{GroupId=$ALB_SG}]"

aws ec2 authorize-security-group-ingress --group-id $RDS_SG \
  --ip-permissions "IpProtocol=tcp,FromPort=5432,ToPort=5432,UserIdGroupPairs=[{GroupId=$ECS_SG}]"
```

`UserIdGroupPairs` em vez de `IpRanges` é o detalhe que importa: a regra
referencia o **Security Group de origem**, então continua correta mesmo quando o
IP da task muda a cada deploy.

### 5. RDS

```bash
aws rds create-db-subnet-group --db-subnet-group-name contacts-db-subnet-group \
  --subnet-ids subnet-088808997aa3853d2 subnet-0fe156680b53c73ff subnet-07452bf60650d814d

aws rds create-db-instance \
  --db-instance-identifier contacts-rds --db-name contacts \
  --engine postgres --engine-version 16.15 \
  --db-instance-class db.t4g.micro --allocated-storage 20 --storage-type gp2 \
  --storage-encrypted \
  --master-username contactsadmin --master-user-password "$DB_PASS" \
  --db-subnet-group-name contacts-db-subnet-group --vpc-security-group-ids $RDS_SG \
  --no-multi-az --no-publicly-accessible \
  --backup-retention-period 1 --no-enable-performance-insights --monitoring-interval 0
```

Provisionamento levou cerca de 4 minutos.

### 6. Secrets Manager

```bash
aws secretsmanager create-secret --name contacts/api-key        --secret-string "$(python -c 'import secrets;print(secrets.token_urlsafe(36))')"
aws secretsmanager create-secret --name contacts/jwt-secret-key --secret-string "$(python -c 'import secrets;print(secrets.token_urlsafe(48))')"
aws secretsmanager create-secret --name contacts/database-url   --secret-string "postgresql+psycopg://contactsadmin:...@contacts-rds...:5432/contacts"
```

### 7. IAM

```bash
aws iam create-role --role-name contacts-ecs-task-execution-role \
  --assume-role-policy-document file://ecs-trust.json

aws iam attach-role-policy --role-name contacts-ecs-task-execution-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy

aws iam put-role-policy --role-name contacts-ecs-task-execution-role \
  --policy-name contacts-read-secrets --policy-document file://secrets-policy.json
```

Trust policy com `Principal: { "Service": "ecs-tasks.amazonaws.com" }`.

### 8. CloudWatch e ECS Cluster

```bash
aws logs create-log-group --log-group-name /ecs/contacts-api
aws logs put-retention-policy --log-group-name /ecs/contacts-api --retention-in-days 7

aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com
aws ecs create-cluster --cluster-name contacts-cluster \
  --capacity-providers FARGATE FARGATE_SPOT
```

### 9. ALB, Target Group e Listener

```bash
aws elbv2 create-load-balancer --name contacts-alb --type application \
  --scheme internet-facing --subnets <3 subnets> --security-groups $ALB_SG

aws elbv2 create-target-group --name contacts-tg --protocol HTTP --port 8000 \
  --vpc-id vpc-07414c760ef25b39b --target-type ip \
  --health-check-path /health --matcher HttpCode=200

aws elbv2 create-listener --load-balancer-arn $ALB_ARN --protocol HTTP --port 80 \
  --default-actions Type=forward,TargetGroupArn=$TG_ARN
```

`--target-type ip` é obrigatório no Fargate: as tasks usam `awsvpc` e têm ENI
própria, não há instância EC2 para registrar.

### 10. Task Definition e Service

```bash
aws ecs register-task-definition --cli-input-json file://taskdef.json

aws ecs create-service --cluster contacts-cluster --service-name contacts-api-service \
  --task-definition contacts-api:2 --desired-count 1 --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[...],securityGroups=[$ECS_SG],assignPublicIp=ENABLED}" \
  --load-balancers "targetGroupArn=$TG_ARN,containerName=contacts-api,containerPort=8000" \
  --health-check-grace-period-seconds 90
```

O `health-check-grace-period-seconds` dá tempo para o entrypoint esperar o banco
e rodar as migrations antes de o ALB começar a avaliar `/health`. Sem isso, o
ALB marcaria a task como unhealthy e o ECS a mataria em loop.

### 11. Usuário admin

```bash
aws ecs run-task --cluster contacts-cluster \
  --task-definition contacts-admin-bootstrap:1 --launch-type FARGATE --count 1 \
  --network-configuration "awsvpcConfiguration={subnets=[...],securityGroups=[$ECS_SG],assignPublicIp=ENABLED}"
# → exit code 0: "Usuario criado com sucesso (id=1, email=usuario@teste.com)."
```

---

## Problemas encontrados

Três problemas reais apareceram, e todos eram **bugs latentes da aplicação** que
o ambiente local nunca revelou.

### 1. Migrations quebravam com senha contendo `%`

**Sintoma:** a task subia, conectava no banco e morria com exit code 1, em loop.
O CloudWatch mostrou:

```text
ValueError: invalid interpolation syntax in
'postgresql+psycopg://contactsadmin:...%3DfREqQL@...' at position 60
```

**Causa raiz:** o `alembic/env.py` injetava a URL com
`config.set_main_option("sqlalchemy.url", settings.database_url)`. O `alembic.ini`
é lido por `ConfigParser`, que interpreta `%` como sintaxe de interpolação. A
senha do RDS foi percent-encoded para caber na URL, e o `%3D` (um `=`) explodiu a
configuração.

Nunca apareceu localmente porque a senha do Docker é `postgres` — sem `%`.

**Correção:** parar de usar `set_main_option` e injetar a URL direto no
dicionário da seção, contornando o `ConfigParser`:

```python
def _configuration_with_url() -> dict:
    configuration = dict(config.get_section(config.config_ini_section, {}) or {})
    configuration["sqlalchemy.url"] = settings.database_url
    return configuration
```

**Além disso**, para reduzir a superfície do problema, a senha do RDS foi
rotacionada usando apenas caracteres *unreserved* da RFC 3986
(`A–Z a–z 0–9 - . _ ~`), que não exigem percent-encoding em URL.

### 2. A senha vazou no CloudWatch pelo traceback

O traceback do erro acima imprimiu a `DATABASE_URL` **completa**, com a senha em
texto puro, no CloudWatch — exatamente o que a aplicação evita fazer em seus
próprios logs, mas que um traceback de biblioteca de terceiros não respeita.

**Remediação executada:**

1. senha do RDS rotacionada (`modify-db-instance --apply-immediately`);
2. secret `contacts/database-url` atualizado;
3. todos os log streams contendo a senha antiga apagados.

**Lição:** logar com cuidado não basta. Qualquer exceção não tratada pode
carregar a string de conexão. Em produção, o caminho robusto é armazenar os
componentes do banco separados (`DB_HOST`, `DB_USER`, `DB_PASSWORD`) e montar a
URL em memória, de modo que nenhuma biblioteca receba a senha dentro de uma
string que ela possa ecoar.

### 3. `psycopg` async não funciona no Windows

Ao validar a correção localmente:

```text
psycopg.InterfaceError: Psycopg cannot use the 'ProactorEventLoop' to run in
async mode.
```

O event loop padrão do Windows é incompatível com o `psycopg` assíncrono. Isso
significa que o caminho "rodar o backend sem Docker" documentado no README
**nunca teria funcionado no Windows** — o problema ficava escondido porque tudo
rodava em container Linux.

**Correção**, em `alembic/env.py` e `app/main.py`:

```python
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
```

Sem efeito em Linux, portanto sem impacto no container.

### Outros percalços (ambiente, não aplicação)

| Sintoma | Causa | Solução |
| --- | --- | --- |
| `aws login` falhava com `TOKEN_EXPIRED` | o comando reaproveita uma sessão ativa do AWS Console no navegador; não havia | usar usuário IAM + access key com `aws configure` |
| `CreateLogGroup` recusava `/ecs/contacts-api` | Git Bash converte `/ecs/...` em caminho Windows | `export MSYS_NO_PATHCONV=1` |
| `CreateCluster`: *Unable to assume the service linked role* | conta nova sem a role do ECS | `aws iam create-service-linked-role --aws-service-name ecs.amazonaws.com` |
| `run-task` ignorava o `entryPoint` do override | `containerOverrides` aceita `command`, não `entryPoint` | invocar como módulo: `["-m","alembic","current"]` |

---

## Operação do dia a dia

### Publicar uma nova versão

```bash
# 1. commit das alterações
git add -A && git commit -m "..."
GIT_SHA=$(git rev-parse --short HEAD)

# 2. build e push
cd backend
docker build --platform linux/amd64 -t contacts-api:$GIT_SHA .
aws ecr get-login-password --profile contacts-lab --region us-east-2 \
  | docker login --username AWS --password-stdin 789223369152.dkr.ecr.us-east-2.amazonaws.com
docker tag contacts-api:$GIT_SHA 789223369152.dkr.ecr.us-east-2.amazonaws.com/contacts-api:$GIT_SHA
docker push 789223369152.dkr.ecr.us-east-2.amazonaws.com/contacts-api:$GIT_SHA

# 3. nova revisão da Task Definition apontando para o novo SHA
#    (editar o campo "image" em taskdef.json)
aws ecs register-task-definition --cli-input-json file://taskdef.json \
  --profile contacts-lab --region us-east-2

# 4. deploy
aws ecs update-service --cluster contacts-cluster --service contacts-api-service \
  --task-definition contacts-api:<nova-revisao> \
  --profile contacts-lab --region us-east-2
```

### Rollback

```bash
aws ecs update-service --cluster contacts-cluster --service contacts-api-service \
  --task-definition contacts-api:1 --profile contacts-lab --region us-east-2
```

### Ver logs

```bash
aws logs tail /ecs/contacts-api --follow --profile contacts-lab --region us-east-2
```

### Diagnosticar task que não sobe

```bash
# por que a task parou
aws ecs describe-tasks --cluster contacts-cluster \
  --tasks $(aws ecs list-tasks --cluster contacts-cluster --desired-status STOPPED \
            --query "taskArns[0]" --output text) \
  --query "tasks[0].{Parada:stoppedReason,Exit:containers[0].exitCode,Motivo:containers[0].reason}"

# eventos do service
aws ecs describe-services --cluster contacts-cluster --services contacts-api-service \
  --query "services[0].events[:10].message"

# saúde do target
aws elbv2 describe-target-health --target-group-arn <TG_ARN>
```

`exitCode: 1` com `reason: null` significa que o **container iniciou e a
aplicação abortou** — o problema está no CloudWatch, não no ECS. Já um erro de
`CannotPullContainerError` aponta para ECR/permissão/arquitetura da imagem.

### Recuperar segredos e credenciais de login

O usuário admin do ambiente AWS **é diferente do usuário local** — são dois
bancos distintos. A senha da AWS foi gerada aleatoriamente pela task de
bootstrap e vive no Secrets Manager; a senha que você escolheu no
`docker compose` não vale aqui.

```bash
export AWS_PROFILE=contacts-lab AWS_DEFAULT_REGION=us-east-2

# API Key da aplicacao (header X-API-Key)
aws secretsmanager get-secret-value --secret-id contacts/api-key   --query SecretString --output text

# e-mail e senha do admin (JSON com name/email/password)
aws secretsmanager get-secret-value --secret-id contacts/admin-bootstrap   --query SecretString --output text

# DSN do banco (contem a senha do RDS)
aws secretsmanager get-secret-value --secret-id contacts/database-url   --query SecretString --output text
```

### Trocar as credenciais do admin

```bash
aws secretsmanager put-secret-value --secret-id contacts/admin-bootstrap \
  --secret-string '{"name":"Seu Nome","email":"voce@dominio.com","password":"SuaSenha"}'

aws ecs run-task --cluster contacts-cluster \
  --task-definition contacts-admin-bootstrap:1 --launch-type FARGATE --count 1 \
  --network-configuration "awsvpcConfiguration={subnets=[subnet-088808997aa3853d2],securityGroups=[sg-09ed1730f50f1571f],assignPublicIp=ENABLED}"
```

Senha com no mínimo 8 caracteres. O e-mail passa pelo validador do Pydantic:
domínios de uso especial como `.local` e `.test` são recusados. Se o e-mail já
existir, a task termina com `Ja existe um usuario com este e-mail.` — use outro
endereço.

---

## Custos

Preços de `us-east-2`, com 1 task e o serviço no ar 24/7.

| Recurso | Custo estimado/mês |
| --- | --- |
| Application Load Balancer | US$ 17–22 |
| RDS `db.t4g.micro` + 20 GB gp2 | ~US$ 14 |
| ECS Fargate (0,25 vCPU / 0,5 GB) | ~US$ 9 |
| Endereços IPv4 públicos (ALB + task) | US$ 7–11 |
| Secrets Manager (4 secrets × US$ 0,40) | US$ 1,60 |
| ECR + CloudWatch Logs | ~US$ 1 |
| **Total** | **~US$ 50–58** |

Com US$ 200 em créditos, isso equivale a **3 a 4 meses** com tudo ligado.

**ALB e RDS cobram por hora mesmo ociosos** — são os dois maiores consumidores.
Se o laboratório ficar parado, derrube a infraestrutura.

### Reduzir custo sem derrubar tudo

```bash
# zera as tasks Fargate (ALB e RDS continuam cobrando)
aws ecs update-service --cluster contacts-cluster --service contacts-api-service \
  --desired-count 0 --profile contacts-lab --region us-east-2

# para o RDS por até 7 dias (o storage continua sendo cobrado)
aws rds stop-db-instance --db-instance-identifier contacts-rds \
  --profile contacts-lab --region us-east-2
```

---

## Teardown

Use [`infra/aws-teardown.sh`](../infra/aws-teardown.sh) para remover tudo, ou
execute na ordem abaixo. **A ordem importa**: dependências impedem a remoção.

```bash
export AWS_PROFILE=contacts-lab AWS_DEFAULT_REGION=us-east-2 MSYS_NO_PATHCONV=1

# 1. Service (zerar antes de apagar)
aws ecs update-service --cluster contacts-cluster --service contacts-api-service --desired-count 0
aws ecs delete-service --cluster contacts-cluster --service contacts-api-service --force

# 2. ALB, listener e target group
aws elbv2 delete-load-balancer --load-balancer-arn <ALB_ARN>
sleep 60   # o ALB precisa sumir antes de liberar o SG e o TG
aws elbv2 delete-target-group --target-group-arn <TG_ARN>

# 3. RDS (sem snapshot final, é laboratório)
aws rds delete-db-instance --db-instance-identifier contacts-rds \
  --skip-final-snapshot --delete-automated-backups
aws rds wait db-instance-deleted --db-instance-identifier contacts-rds
aws rds delete-db-subnet-group --db-subnet-group-name contacts-db-subnet-group

# 4. Cluster
aws ecs delete-cluster --cluster contacts-cluster

# 5. Security Groups (na ordem inversa das dependências)
aws ec2 delete-security-group --group-id <RDS_SG>
aws ec2 delete-security-group --group-id <ECS_SG>
aws ec2 delete-security-group --group-id <ALB_SG>

# 6. Secrets (sem período de recuperação)
for s in contacts/database-url contacts/api-key contacts/jwt-secret-key contacts/admin-bootstrap; do
  aws secretsmanager delete-secret --secret-id $s --force-delete-without-recovery
done

# 7. ECR, logs e IAM
aws ecr delete-repository --repository-name contacts-api --force
aws logs delete-log-group --log-group-name /ecs/contacts-api
aws iam delete-role-policy --role-name contacts-ecs-task-execution-role --policy-name contacts-read-secrets
aws iam detach-role-policy --role-name contacts-ecs-task-execution-role \
  --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
aws iam delete-role --role-name contacts-ecs-task-execution-role

# 8. Budgets (opcional — são gratuitos)
aws budgets delete-budget --account-id 789223369152 --budget-name contacts-zero-spend --region us-east-1
aws budgets delete-budget --account-id 789223369152 --budget-name contacts-credit-burn --region us-east-1
```

Depois do teardown, desative a access key em **IAM → Users → Security
credentials → Deactivate**.

---

## Próximos passos

### 1. Apagar o secret temporário do admin

Depois de guardar a senha em lugar seguro:

```bash
aws secretsmanager delete-secret --secret-id contacts/admin-bootstrap \
  --force-delete-without-recovery --profile contacts-lab --region us-east-2
```

### 2. HTTPS

O endpoint está em **HTTP**. Os logs do CloudWatch mostram bots varrendo o ALB
com paths de exploit PHP poucos minutos após a publicação — normal para qualquer
endpoint público, mas confirma que tráfego em texto puro não deve receber
credenciais reais por muito tempo.

```text
Route 53 (ou domínio existente)
        │
        ▼
AWS Certificate Manager (certificado DNS-validated, gratuito)
        │
        ▼
Listener HTTPS :443 no ALB
        │
        └── Listener :80 com redirect 301 → :443
```

Depois disso, atualizar `CORS_ORIGINS` para o domínio real do frontend.

### 3. CI/CD com OIDC

Fluxo pretendido:

```text
git push → GitHub Actions → test → docker build → ECR push → ECS deploy
```

A autenticação deve usar **GitHub OIDC → IAM Role**, e não
`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` como secrets permanentes no
repositório. O OIDC emite credenciais temporárias por execução, sem chave
estática para vazar ou rotacionar.

### 4. Infraestrutura como código

Todo este deploy foi feito por CLI, propositalmente, para entender cada recurso.
O passo natural é migrar para Terraform ou AWS CDK, tornando o ambiente
reproduzível e revisável em pull request.
