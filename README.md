# Contatos — FastAPI + PostgreSQL + Flutter + AWS + RDS

Aplicação completa de agenda de contatos: API REST em **Python/FastAPI**, banco
**PostgreSQL**, aplicativo **Flutter** e ambiente local pronto via **Docker
Compose**.

O Flutter nunca acessa o banco diretamente — todo consumo passa pela API,
autenticado com **JWT** e protegido por uma **API Key** de aplicação.

A recuperação de senha usa **mensageria**: a API publica um evento no **Amazon
SQS** e um **worker** separado envia o e-mail pelo **Amazon SES** — ver
[Password Recovery Architecture](#password-recovery-architecture).

```text
┌─────────────────────────────┐
│         Flutter             │
│  Android · iOS · Web ·      │
│  Windows · macOS · Linux    │
└──────────────┬──────────────┘
               │  REST / JSON
               │  X-API-Key: <chave da aplicação>
               │  Authorization: Bearer <JWT do usuário>
               ▼
┌─────────────────────────────┐
│          FastAPI            │
│  api → services →           │
│  repositories → models      │
└──────────────┬──────────────┘
               │  SQLAlchemy 2 (async)
               ▼
┌─────────────────────────────┐
│         PostgreSQL          │
└─────────────────────────────┘
```

---

## Índice

- [Pré-requisitos](#pré-requisitos)
- [Início rápido](#início-rápido)
- [Rodando no dia a dia](#rodando-no-dia-a-dia)
- [Configuração (`.env`)](#configuração-env)
- [Rodando o backend sem Docker](#rodando-o-backend-sem-docker)
- [Migrations](#migrations)
- [Testes](#testes)
- [A API](#a-api)
- [Banco de dados](#banco-de-dados)
- [Password Recovery Architecture](#password-recovery-architecture)
- [Estrutura do projeto](#estrutura-do-projeto)
- [Como o frontend funciona](#como-o-frontend-funciona)
- [Sobre a API Key no Flutter](#sobre-a-api-key-no-flutter)
- [Logs](#logs)
- [Decisões arquiteturais](#decisões-arquiteturais)
- [Deploy na AWS](#deploy-na-aws)
- [Solução de problemas](#solução-de-problemas)

---

## Pré-requisitos

| Ferramenta         | Versão   | Para quê                         | Verificar             |
| ------------------ | -------- | -------------------------------- | --------------------- |
| **Docker Desktop** | 24+      | subir API + PostgreSQL           | `docker --version`    |
| **Flutter SDK**    | 3.35+    | rodar o aplicativo               | `flutter --version`   |
| **Git**            | qualquer | clonar o repositório             | `git --version`       |

Isso é tudo. **Você não precisa instalar Python nem PostgreSQL** — os dois rodam
dentro dos containers. (Python só é necessário se você quiser rodar o backend
fora do Docker; veja [Rodando o backend sem Docker](#rodando-o-backend-sem-docker).)

Com o Docker Desktop aberto e rodando, siga adiante.

---

## Início rápido

### 1. Clonar

```bash
git clone https://github.com/<usuario>/<repositorio>.git
cd <repositorio>
```

### 2. Criar o arquivo de configuração

O `.env` não vai para o repositório (contém segredos). Crie o seu a partir do
exemplo:

```bash
# Linux / macOS
cp backend/.env.example backend/.env
```

```powershell
# Windows (PowerShell)
Copy-Item backend\.env.example backend\.env
```

Os valores padrão já funcionam para desenvolvimento local — **não precisa editar
nada agora**.

### 3. Subir o backend

Na **raiz do projeto**:

```bash
docker compose up --build
```

A primeira execução baixa as imagens e leva alguns minutos. Você saberá que deu
certo quando aparecer:

```text
contacts-api  | [entrypoint] banco de dados disponivel.
contacts-api  | [entrypoint] aplicando migrations...
contacts-api  | INFO  [alembic.runtime.migration] Running upgrade  -> 0001
contacts-api  | ... "message": "Application startup complete."
```

As migrations são aplicadas automaticamente — não há passo manual.

Confira no navegador:

| Recurso | URL                            |
| ------- | ------------------------------ |
| Swagger | http://localhost:8000/docs     |
| ReDoc   | http://localhost:8000/redoc    |
| Health  | http://localhost:8000/health   |

O `/health` deve responder `{"status":"ok","database":"ok",...}`.

### 4. Criar o primeiro usuário

Em **outro terminal** (deixe o anterior com os logs rodando):

```bash
docker compose exec api python -m app.scripts.create_admin
```

O script pergunta **nome**, **e-mail** e **senha** (mínimo 8 caracteres). A senha
não aparece na tela e nunca é gravada em log — é armazenada como hash bcrypt.

> Não existe senha administrativa embutida no código. Este passo é obrigatório.

### 5. Rodar o aplicativo

Em outro terminal, **dentro da pasta `frontend`**:

```bash
cd frontend
flutter pub get
flutter run -d chrome
```

Faça login com o usuário que você acabou de criar. Pronto: listar, incluir,
editar e excluir contatos.

> `flutter run` precisa ser executado dentro de `frontend/` (onde está o
> `pubspec.yaml`), **não** na raiz do projeto.

---

## Rodando no dia a dia

São dois processos independentes, em dois terminais:

```text
Terminal 1 — raiz do projeto          Terminal 2 — pasta frontend/
        │                                      │
   docker compose up                     flutter run -d chrome
        │                                      │
        ▼                                      ▼
  API + PostgreSQL                        App no navegador
  + worker de e-mail                            │
  localhost:8000                                │
        ▲                                       │
        └───────── chamadas REST ───────────────┘
```

> **Dependência externa do worker:** não há emulador local de SQS/SES. O
> container `worker` (e o endpoint `forgot-password`) falam com os serviços
> **reais** da AWS. Isso exige um profile válido em `~/.aws` e
> `SQS_EMAIL_QUEUE_URL` / `SES_SENDER_EMAIL` preenchidos em `backend/.env`.
> Sem isso o compose sobe normalmente, a API e o CRUD funcionam, mas o
> `forgot-password` devolve `500` e o worker encerra com
> `worker_misconfigured`. Decisão documentada em
> [`docs/aws-async-password-recovery.md`](docs/aws-async-password-recovery.md).
>
> **Ao testar o fluxo na AWS, pare o worker local** (`docker compose stop
> worker`): ele consome a **mesma fila** do worker no ECS, e os dois competem
> pelas mesmas mensagens. Alternativamente, aponte o ambiente local para uma
> fila própria com `SQS_EMAIL_QUEUE_URL`.

### Backend (na raiz)

```bash
docker compose up            # sobe mostrando os logs (Ctrl+C para parar)
docker compose up -d         # sobe em segundo plano
docker compose logs -f api      # acompanhar os logs da API
docker compose logs -f worker  # acompanhar o consumer da fila
docker compose ps            # ver status dos containers
docker compose down          # parar (mantém os dados do banco)
docker compose down -v       # parar e APAGAR o banco
```

O `--build` só é necessário quando mudar código Python ou `requirements.txt`:

```bash
docker compose up -d --build api worker
```

### Frontend (em `frontend/`)

```bash
flutter run -d chrome     # navegador
flutter run -d windows    # Windows desktop
flutter run               # dispositivo/emulador conectado
flutter devices           # listar o que está disponível
```

Enquanto o app roda, no terminal: `r` = hot reload, `R` = hot restart,
`q` = sair.

### Onde os dados ficam

O PostgreSQL roda no container `contacts-db` e grava no volume Docker
`contacts_postgres_data` — não em uma pasta do projeto. Por isso os dados
sobrevivem a `docker compose down` e só somem com `docker compose down -v`.

Para inspecionar o banco:

```bash
docker compose exec db psql -U postgres -d contacts
```

Ou conecte um cliente gráfico (DBeaver, pgAdmin) em `localhost:5432`, banco
`contacts`, usuário `postgres`, senha `postgres`. A porta é publicada **apenas em
`127.0.0.1`**, então não fica exposta na rede.

---

## Configuração (`.env`)

### `backend/.env` — configuração da **aplicação**

| Variável               | Descrição                                                    |
| ---------------------- | ------------------------------------------------------------ |
| `APP_ENV`              | `development` \| `staging` \| `production`                   |
| `APP_ROLE`             | `api` \| `worker` — qual processo está subindo (a imagem é a mesma) |
| `DATABASE_URL`         | DSN do PostgreSQL (`postgresql+psycopg://...`)               |
| `API_KEY`              | Valor esperado no header `X-API-Key`                         |
| `JWT_SECRET_KEY`       | Segredo de assinatura do JWT                                 |
| `JWT_ALGORITHM`        | Padrão `HS256`                                               |
| `JWT_EXPIRE_MINUTES`   | Expiração do token, em minutos                               |
| `CORS_ORIGINS`         | `*` em dev; lista separada por vírgula em produção           |
| `LOG_LEVEL` / `LOG_JSON` | Nível e formato do log                                     |
| `ADMIN_NAME` / `ADMIN_EMAIL` / `ADMIN_PASSWORD` | Bootstrap opcional do primeiro usuário (**apenas** desenvolvimento) |

Recuperação de senha (SQS + SES):

| Variável                            | Descrição                                              |
| ----------------------------------- | ------------------------------------------------------ |
| `AWS_REGION`                        | Região dos serviços AWS (`us-east-2`)                  |
| `SQS_EMAIL_QUEUE_URL`               | URL da fila `contacts-email-queue`                     |
| `SQS_WAIT_TIME_SECONDS`             | Long polling do worker (padrão `20`)                   |
| `SQS_VISIBILITY_TIMEOUT_SECONDS`    | Padrão `60` — cobre o pior caso do SES                 |
| `SES_SENDER_EMAIL`                  | Remetente **verificado** no SES                        |
| `SES_SENDER_NAME`                   | Nome exibido no remetente                              |
| `PASSWORD_RESET_EXPIRE_MINUTES`     | Validade do código (padrão `15`)                       |
| `PASSWORD_RESET_MAX_ATTEMPTS`       | Tentativas por código (padrão `5`)                     |
| `PASSWORD_RESET_MAX_REQUESTS_PER_EMAIL` / `_PER_IP` | Rate limiting do `forgot-password`     |

> **Nunca** coloque `AWS_ACCESS_KEY_ID` ou `AWS_SECRET_ACCESS_KEY` no `.env`.
> Localmente o `boto3` usa o profile de `~/.aws` (montado read-only no
> compose); na AWS, a IAM Task Role fornece credenciais temporárias
> automaticamente.

Gere segredos fortes com:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

> Com `APP_ENV=production` a aplicação **se recusa a subir** se `API_KEY` ou
> `JWT_SECRET_KEY` estiverem com o valor de exemplo ou tiverem menos de 16
> caracteres, ou se `CORS_ORIGINS=*`. É uma trava proposital contra publicar com
> configuração de desenvolvimento.

### `.env` da raiz — configuração da **infraestrutura** (opcional)

Só é necessário se você quiser mudar os padrões do Docker Compose:
`POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT`,
`API_PORT`, `AWS_PROFILE`, `AWS_REGION`. Veja [`.env.example`](.env.example).

Útil, por exemplo, se a porta 5432 já estiver ocupada na sua máquina:

```env
POSTGRES_PORT=5433
```

### Se você mudar a `API_KEY`

O Flutter usa o valor de `backend/.env.example` como padrão. Ao trocar a chave,
passe a nova para o app:

```bash
flutter run -d chrome --dart-define=API_KEY=sua-nova-chave
```

---

## Rodando o backend sem Docker

Requer **Python 3.12+** e um PostgreSQL acessível.

```bash
cd backend

python -m venv .venv
.venv\Scripts\activate            # Windows
# source .venv/bin/activate       # Linux/macOS

pip install -r requirements-dev.txt
cp .env.example .env
```

Ajuste a `DATABASE_URL` no `.env` para o host local (`localhost`, não `db`):

```env
DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:5432/contacts
```

Crie o banco, se ainda não existir:

```sql
CREATE DATABASE contacts;
```

E então:

```bash
alembic upgrade head
python -m app.scripts.create_admin
uvicorn app.main:app --reload --port 8000
```

---

## Migrations

Gerenciadas pelo **Alembic**. No Docker elas rodam sozinhas no start do
container; os comandos abaixo servem para quando você alterar os modelos.

```bash
cd backend

alembic upgrade head                              # aplica todas
alembic downgrade -1                              # desfaz a última
alembic revision --autogenerate -m "descricao"    # gera uma nova
alembic current                                   # revisão aplicada
alembic history                                   # histórico
```

Dentro do container:

```bash
docker compose exec api alembic upgrade head
```

---

## Testes

### Backend

```bash
cd backend
.venv\Scripts\activate     # ou: source .venv/bin/activate
pytest
```

Os testes usam **SQLite em memória** (via `aiosqlite`) — não precisam de
PostgreSQL nem de Docker, mas exercitam exatamente o mesmo código async de
produção.

O SQS e o SES também não são acessados: a fila é substituída por um duplo em
memória e o cliente do SES por um *fake*. **Nenhum e-mail real é enviado pela
suíte.**

**79 testes** cobrindo:

*Autenticação e contatos (28)*

- login válido, senha incorreta, usuário inexistente, usuário inativo
- login com e-mail malformado (`422`)
- API Key ausente e API Key inválida
- JWT ausente, malformado, expirado e assinado com outro segredo
- criar, listar, paginar, buscar, consultar, alterar e excluir contato
- busca em `name`, `email`, `company` e `phone`
- `404` em consulta, alteração e exclusão inexistentes
- health check com verificação do banco

*Recuperação de senha (31)*

- e-mail existente publica o evento; e-mail inexistente devolve **resposta
  idêntica** e não publica nada
- usuário inativo não gera token
- API Key inválida (`401`); nenhum dos dois endpoints exige JWT
- rate limit por IP (`429`) e por e-mail (resposta neutra, sem publicar)
- código gerado tem 6 dígitos e não se repete
- banco armazena **apenas o hash**, com a expiração configurada
- novo pedido invalida o código anterior
- reset com código válido, errado, expirado, já usado e após tentativas
  esgotadas
- código de um usuário não funciona para outro
- senha fora da política (`422`) e login com a nova senha
- payload do evento não contém senha, hash, API Key nem segredo do JWT

*Worker (20)*

- mensagem válida envia pelo SES e só então é apagada da fila
- lote com várias mensagens
- payload inválido (JSON quebrado, tipo desconhecido, campo faltando, campo
  extra) **não é apagado** — segue para a DLQ
- falha do SES mantém a mensagem na fila e antecipa a reentrega
- mensagem que falhou é entregue de novo e tem sucesso no retry
- entrega duplicada não envia segundo e-mail (idempotência)
- evento que falhou **não** é marcado como processado
- expiração e limite de tamanho do cache de idempotência
- conteúdo do e-mail: código, prazo e ausência de dado sensível

### Frontend

```bash
cd frontend
flutter analyze
flutter test
```

Testes de **integração real** contra a API (exigem `docker compose up` e o
usuário `usuario@teste.com` / `SenhaForte123`):

```bash
flutter test test/api_integration_test.dart --dart-define=API_BASE_URL=http://localhost:8000
```

Cobrem o fluxo login → criar → buscar → editar → excluir, credenciais inválidas e
o tratamento global de `401`. Sem a API no ar, são ignorados automaticamente em
vez de falhar.

Os testes unitários do Flutter também cobrem a política de senha, a confirmação
e o formato do código de recuperação — as mesmas regras validadas no backend.

---

## A API

Base: `http://localhost:8000/api/v1`

### Segurança em duas camadas

```text
X-API-Key  ──►  identifica a APLICAÇÃO cliente   (dependency require_api_key)
     +
Bearer JWT ──►  autentica o USUÁRIO              (dependency get_current_user)
```

- `POST /auth/login` exige **apenas** a API Key (o JWT ainda não existe).
- `POST /auth/forgot-password` e `POST /auth/reset-password` também exigem
  **apenas** a API Key — o usuário perdeu o acesso à conta, é justamente por
  isso que está nesse fluxo. A autorização do reset vem do código enviado por
  e-mail.
- Todos os demais endpoints de `/api/v1` exigem **as duas** credenciais.
- `GET /health` é público (consumido por Docker/ECS/ALB).

A API Key é exigida no nível do *router*, então qualquer endpoint novo em
`/api/v1` já nasce protegido.

### Endpoints

| Método   | Rota                          | Descrição                               | Sucesso |
| -------- | ----------------------------- | --------------------------------------- | ------- |
| `POST`   | `/auth/login`                 | Autentica e devolve o JWT               | `200`   |
| `GET`    | `/auth/me`                    | Dados do usuário autenticado            | `200`   |
| `POST`   | `/auth/forgot-password`       | Solicita o código de recuperação        | `202`   |
| `POST`   | `/auth/reset-password`        | Redefine a senha com o código           | `200`   |
| `GET`    | `/contacts`                   | Lista com `page`, `page_size`, `search` | `200`   |
| `GET`    | `/contacts/{id}`              | Consulta um contato                     | `200`   |
| `POST`   | `/contacts`                   | Cria um contato                         | `201`   |
| `PUT`    | `/contacts/{id}`              | Atualiza um contato                     | `200`   |
| `DELETE` | `/contacts/{id}`              | Exclui um contato                       | `204`   |
| `GET`    | `/health` *(fora do /api/v1)* | Aplicação + conexão com o banco         | `200`   |

### Login

```http
POST /api/v1/auth/login
X-API-Key: <API_KEY>
Content-Type: application/json

{ "email": "usuario@teste.com", "password": "senha" }
```

```json
{
  "access_token": "eyJhbGciOiJIUzI1NiIs...",
  "token_type": "bearer",
  "expires_in": 3600,
  "user": { "id": 1, "name": "Mauricio", "email": "usuario@teste.com" }
}
```

O JWT carrega `sub` (e-mail), `user_id`, `iat` e `exp`. A expiração vem de
`JWT_EXPIRE_MINUTES`.

### Listagem, busca e paginação

`search` procura simultaneamente em **name, email, company e phone**
(case-insensitive):

```http
GET /api/v1/contacts?page=1&page_size=20&search=joao
```

```json
{ "items": [ ... ], "total": 42, "page": 1, "page_size": 20, "pages": 3 }
```

### Padrão de erro

Todos os erros seguem o mesmo formato — **nunca** com stack trace:

```json
{ "detail": "Contato nao encontrado.", "code": "contact_not_found" }
```

Erros de validação incluem o detalhe por campo:

```json
{
  "detail": "Dados invalidos.",
  "code": "validation_error",
  "errors": [{ "field": "name", "message": "O nome e obrigatorio.", "type": "value_error" }]
}
```

Status utilizados: `200`, `201`, `204`, `400`, `401`, `403`, `404`, `409`, `422`,
`500` e `503` (health degradado).

### Testar pelo Swagger

1. Abra http://localhost:8000/docs
2. Clique em **Authorize**
3. Em `ApiKeyAuth`, informe o valor de `API_KEY`
4. Execute `POST /api/v1/auth/login` e copie o `access_token` da resposta
5. Volte em **Authorize** e cole o token em `BearerAuth`
6. Os endpoints de contatos passam a responder normalmente

---

## Banco de dados

### `users`

| Coluna          | Tipo         | Regras                            |
| --------------- | ------------ | --------------------------------- |
| `id`            | integer      | chave primária                    |
| `name`          | varchar(120) | obrigatório                       |
| `email`         | varchar(255) | obrigatório, **único**, indexado  |
| `password_hash` | varchar(255) | bcrypt — nunca em texto puro      |
| `active`        | boolean      | default `true`                    |
| `created_at`    | timestamptz  | UTC                               |
| `updated_at`    | timestamptz  | UTC, atualizado a cada gravação   |

### `contacts`

| Coluna       | Tipo         | Regras                                 |
| ------------ | ------------ | -------------------------------------- |
| `id`         | integer      | chave primária                         |
| `name`       | varchar(150) | obrigatório, indexado                  |
| `email`      | varchar(255) | opcional, indexado                     |
| `phone`      | varchar(30)  | opcional                               |
| `company`    | varchar(150) | opcional                               |
| `notes`      | text         | opcional                               |
| `created_by` | integer      | FK → `users.id` (`ON DELETE RESTRICT`) |
| `created_at` | timestamptz  | UTC                                    |
| `updated_at` | timestamptz  | UTC                                    |

### `password_reset_tokens`

| Coluna          | Tipo        | Regras                                        |
| --------------- | ----------- | --------------------------------------------- |
| `id`            | integer     | chave primária                                |
| `user_id`       | integer     | FK → `users.id` (`ON DELETE CASCADE`), indexado |
| `token_hash`    | varchar(64) | **HMAC-SHA256 do código** — nunca o código    |
| `expires_at`    | timestamptz | UTC, `PASSWORD_RESET_EXPIRE_MINUTES` à frente |
| `used_at`       | timestamptz | UTC, nulo enquanto o código não foi usado     |
| `attempt_count` | integer     | default `0`, limitado por `PASSWORD_RESET_MAX_ATTEMPTS` |
| `created_at`    | timestamptz | UTC                                           |
| `updated_at`    | timestamptz | UTC                                           |

O código de 6 dígitos **nunca** é persistido. O banco guarda apenas
`HMAC-SHA256(pepper, "{user_id}:{código}")`; um SHA-256 puro de 6 dígitos seria
quebrado por força bruta em segundos se o banco vazasse. Detalhes em
[Password Recovery Architecture](#password-recovery-architecture).

Os timestamps têm default no Python **e** no servidor, garantindo UTC mesmo em
inserts feitos fora da aplicação.

---

## Password Recovery Architecture

O fluxo "Esqueci minha senha" é **assíncrono e orientado a eventos**. A API não
envia e-mail: ela publica um evento e responde.

```text
                         ┌───────────────┐
                         │    Flutter    │
                         └───────┬───────┘
                                 │ POST /auth/forgot-password
                                 │ X-API-Key (sem JWT)
                                 ▼
                         ┌───────────────┐
                         │    FastAPI    │
                         └───────┬───────┘
                                 │
                    ┌────────────┴────────────┐
                    ▼                         ▼
             RDS PostgreSQL                  SQS
          (grava só o HMAC             contacts-email-queue
           do código)                         │
                                              │ falhou 3x
                                              ├──────────► contacts-email-dlq
                                              ▼
                                        Worker Python
                                      (ECS Fargate, 1 task)
                                              │
                                              ▼
                                             SES
                                              │
                                              ▼
                                            Email
```

### Por que uma fila

| Ganho | Como aparece aqui |
| --- | --- |
| **Desacoplamento** | A API não conhece o SES; trocar de provedor muda só o worker |
| **Tempo de resposta** | O `202` sai em milissegundos; o SES leva o tempo dele |
| **Resiliência** | SES instável não derruba o `forgot-password` |
| **Retry** | Nativo do SQS — mensagem não confirmada volta a ficar visível |
| **Isolamento de falha** | Mensagem defeituosa vai para a DLQ sem travar a fila |
| **Escala independente** | Um pico de e-mails não consome capacidade da API |

Sem a fila, o usuário esperaria o SES dentro do request, uma falha do SES
viraria erro na tela mesmo com o token já gravado, e o retry teria que ser
implementado na mão dentro do endpoint.

### Producer e consumer

| | Producer | Consumer |
| --- | --- | --- |
| Processo | `contacts-api-service` | `contacts-email-worker` |
| Código | [`app/services/password_reset_service.py`](backend/app/services/password_reset_service.py) | [`worker/email_worker.py`](backend/worker/email_worker.py) |
| Comando | `uvicorn app.main:app` | `python -m worker.email_worker` |
| Imagem Docker | **a mesma** | **a mesma** |
| Permissão IAM | `sqs:SendMessage` | `sqs:ReceiveMessage/DeleteMessage/ChangeMessageVisibility` + `ses:SendEmail` |

O `boto3` é síncrono; a publicação passa por `asyncio.to_thread` para não
bloquear o event loop do FastAPI.

### Fila, retry e DLQ

| Atributo | Valor | Por quê |
| --- | --- | --- |
| Tipo | **Standard** | Ordem não importa e duplicata é tolerável; FIFO limitaria o throughput sem ganho |
| `VisibilityTimeout` | **60s** | Cobre o pior caso do SES: 5s connect + 15s read × 3 tentativas + margem |
| Long polling | **20s** | Menos chamadas vazias, menor custo e menor latência |
| Retenção | **1 dia** | O código expira em 15 min; guardar 4 dias (padrão) não serve para nada |
| `maxReceiveCount` | **3** | Duas retentativas cobrem falha transitória; a terceira indica problema real |
| Criptografia | **SSE-SQS** | Em repouso, chave gerenciada pela AWS, sem custo |

O worker **só apaga a mensagem depois do sucesso confirmado**. Em qualquer
falha ele não apaga — nem quando o payload é inválido — e deixa o redrive levar
para a DLQ, que retém por 14 dias para inspeção.

### At-least-once e idempotência

O SQS Standard entrega **at-least-once**: a premissa "uma mensagem = uma
execução" é falsa. A mesma mensagem pode chegar duas vezes se o `DeleteMessage`
falhar após o envio, se o processamento passar do visibility timeout ou se uma
task for substituída no meio do lote.

O worker guarda os `event_id` já processados num cache TTL em memória
([`worker/idempotency.py`](backend/worker/idempotency.py)), registrado **só após
o sucesso**. Isso cobre reentrega para a mesma task — o caso dominante com
`desired-count=1`. Não cobre múltiplas tasks em paralelo; para escalar, a
evolução é DynamoDB com `attribute_not_exists(event_id)`. O pior caso da falha
é o usuário receber o mesmo código duas vezes, sem efeito destrutivo.

### Segurança do reset

| Proteção | Como |
| --- | --- |
| Código imprevisível | `secrets.randbelow` (CSPRNG), **nunca `random`** |
| Banco sem o código | Só `HMAC-SHA256(pepper, "{user_id}:{código}")` |
| Comparação segura | `hmac.compare_digest` — tempo constante |
| Expiração | 15 minutos (`PASSWORD_RESET_EXPIRE_MINUTES`) |
| Uso único | `used_at` marcado no sucesso; nunca reutilizável |
| Limite de tentativas | 5 (`PASSWORD_RESET_MAX_ATTEMPTS`), contabilizado **antes** da comparação |
| Só o código mais recente vale | Um novo pedido invalida os anteriores |
| Sem enumeração de usuários | Resposta idêntica para e-mail cadastrado e não cadastrado |
| Rate limiting | Por IP (`429`) e por e-mail (resposta neutra, sem publicar) |
| Hashing da nova senha | `bcrypt`, o **mesmo** do login e do cadastro |

O `reset-password` devolve um único erro — `400 invalid_reset_code` — para
código errado, expirado, já usado, tentativas esgotadas e usuário inexistente.
Mensagens distintas virariam um oráculo.

**Limitação assumida:** JWTs emitidos antes da troca continuam válidos até
expirar (máx. 60 min). A aplicação usa JWT stateless sem revogação; uma
blacklist exigiria I/O compartilhado em todo request autenticado.

### IAM e credenciais

Nenhuma credencial AWS existe no código, na imagem ou na Task Definition:

```text
local  →  profile contacts-lab de ~/.aws (montado read-only no compose)
ECS    →  IAM Task Role, credenciais temporárias automáticas
```

Duas Task Roles novas, uma por processo, cada uma com **uma** política restrita
à fila e à identidade SES do projeto. Nenhum `AdministratorAccess`, nenhum
`Resource: "*"`, nenhum wildcard de ação.

### CloudWatch

Um `correlation_id` atravessa o fluxo inteiro — HTTP → FastAPI → SQS → worker →
SES — e carimba todo log dos dois serviços, permitindo reconstruir a operação
com uma única busca:

```sql
fields @timestamp, @logStream, message, event_id, ses_message_id
| filter correlation_id = 'a1b2c3d4e5f6'
| sort @timestamp asc
```

Nunca são registrados: código, senha, `password_hash`, JWT, API Key,
`DATABASE_URL` ou o corpo da mensagem SQS.

### Documentação completa

[`docs/aws-async-password-recovery.md`](docs/aws-async-password-recovery.md) —
decisões, trade-offs, inventário de recursos, custos e limitações.

---

## Estrutura do projeto

```text
.
├── docker-compose.yml          # FastAPI + PostgreSQL + worker de e-mail
├── .env.example                # variáveis do compose (infra)
├── .gitattributes              # normalização de fim de linha (LF)
├── .gitignore
│
├── backend/
│   ├── app/
│   │   ├── main.py             # composição da aplicação (sem regra de negócio)
│   │   ├── api/                # auth.py · contacts.py · health.py · router.py
│   │   ├── core/               # config · security · dependencies · exceptions · logging · rate_limit
│   │   ├── database/           # database.py (engine/sessão) · base.py (Base + timestamps)
│   │   ├── events/             # schemas.py — contrato dos eventos publicados no SQS
│   │   ├── integrations/aws/   # client.py (boto3) · sqs.py · ses.py
│   │   ├── models/             # user.py · contact.py · password_reset_token.py
│   │   ├── schemas/            # auth · user · contact · common
│   │   ├── services/           # auth_service · contact_service · password_reset_service
│   │   ├── repositories/       # user · contact · password_reset (acesso a dados)
│   │   └── scripts/            # create_admin.py
│   ├── worker/                 # consumer do SQS (mesma imagem, outro comando)
│   │   ├── email_worker.py     # poll → valida → SES → delete
│   │   └── idempotency.py      # cache de event_id já processados
│   ├── alembic/                # migrations (env.py async + versions/)
│   ├── tests/                  # pytest
│   ├── Dockerfile
│   ├── entrypoint.sh           # espera o banco → migrations → uvicorn (ou worker)
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   └── .env.example            # variáveis da APLICAÇÃO
│
└── frontend/
    ├── lib/
    │   ├── main.dart           # injeção de dependências + AuthGate
    │   ├── config/             # app_config.dart (baseUrl, API Key, page size)
    │   ├── core/               # api_exception.dart · validators.dart
    │   ├── models/             # user · contact · paginated_result
    │   ├── services/           # api_client · auth_service · contact_service · token_storage
    │   ├── state/              # auth_controller · contacts_controller (ChangeNotifier)
    │   ├── screens/            # login/ · contacts/
    │   ├── widgets/            # app_feedback · contact_tile
    │   └── theme/              # app_theme.dart
    └── test/                   # unitários + integração contra a API real
```

### Camadas do backend

| Camada             | Responsabilidade                                         |
| ------------------ | -------------------------------------------------------- |
| `app/api`          | Rotas HTTP, status codes, documentação OpenAPI            |
| `app/services`     | Regras de negócio (não conhecem HTTP)                     |
| `app/repositories` | Acesso a dados (não conhecem regra de negócio)            |
| `app/models`       | Mapeamento ORM (SQLAlchemy 2)                             |
| `app/schemas`      | Contratos de entrada/saída (Pydantic)                     |
| `app/events`       | Contratos dos eventos publicados no SQS (Pydantic)        |
| `app/integrations` | Fronteira com serviços externos — toda chamada `boto3`    |
| `worker`           | Consumer do SQS; compartilha config, logging e schemas    |
| `app/core`         | Configuração, segurança, dependências, exceções, logging  |
| `app/database`     | Engine, sessão e base declarativa                         |

---

## Como o frontend funciona

### Configuração do endpoint

O endereço da API **não** está espalhado pelo código: tudo passa por
`ApiConfig.baseUrl`, em
[`lib/config/app_config.dart`](frontend/lib/config/app_config.dart).

| Plataforma                                | `baseUrl` padrão        |
| ----------------------------------------- | ----------------------- |
| Web, Windows, macOS, Linux, iOS Simulator | `http://localhost:8000` |
| **Android Emulator**                      | `http://10.0.2.2:8000`  |

O emulador Android não enxerga `localhost` do host — daí o `10.0.2.2`. Isso já
está tratado automaticamente.

Para apontar para outro ambiente:

```bash
flutter run \
  --dart-define=API_BASE_URL=https://api.meudominio.com \
  --dart-define=API_KEY=chave-do-ambiente
```

```bash
flutter build apk --release \
  --dart-define=API_BASE_URL=https://api.meudominio.com \
  --dart-define=API_KEY=chave-do-ambiente
```

### `ApiClient` (Dio)

[`lib/services/api_client.dart`](frontend/lib/services/api_client.dart)
centraliza tudo o que seria repetido em cada tela:

- injeta `X-API-Key`, `Authorization: Bearer <JWT>` e `Content-Type`;
- converte `DioException` em `ApiException` com mensagem amigável em português;
- trata **globalmente** o `401`.

### Tratamento global de 401

```text
qualquer requisição → 401
        │
        ├── ApiClient limpa o JWT do armazenamento seguro
        ├── ApiClient chama onUnauthorized()
        │        ├── ContactsController.reset()
        │        └── AuthController.handleSessionExpired()
        └── AuthGate observa o status e mostra a LoginScreen
                 └── LoginScreen exibe "Sua sessão expirou."
```

Nenhuma tela implementa essa lógica.

### Armazenamento do token

`flutter_secure_storage` — Keychain (iOS/macOS), EncryptedSharedPreferences
(Android), DPAPI (Windows), WebCrypto (navegador). O token **nunca** vai para
`SharedPreferences`/`localStorage` em texto puro. `TokenStorage` expõe
`saveSession`, `readToken`, `readUser` e `clear` (logout).

### Telas

- **Login** — e-mail, senha, indicador de carregamento e mensagem específica para
  credenciais inválidas.
- **Contatos** — lista com nome, telefone, e-mail e empresa; busca com debounce;
  scroll infinito; pull-to-refresh; botão de atualizar; FAB adicionar; editar e
  excluir por item; logout.
- **Formulário** — nome (obrigatório), e-mail (formato validado quando
  informado), telefone, empresa e observações; usado tanto para inclusão quanto
  para alteração.
- **Exclusão** — sempre confirmada com *"Tem certeza que deseja excluir este
  contato?"*, seguida da atualização da listagem.

---

## Sobre a API Key no Flutter

A API Key faz parte da configuração do aplicativo neste projeto para demonstrar o
mecanismo. Entretanto:

> ⚠️ **Uma API Key embutida em um aplicativo Flutter/mobile não deve ser
> considerada um segredo forte.** O binário pode ser inspecionado e a chave
> extraída.

Aqui ela funciona como **camada adicional de identificação e controle do cliente
da API**. A autenticação e a autorização reais dos usuários dependem do **JWT**
emitido pelo backend após o login.

Em produção, considere ainda: rotação periódica da chave, rate limiting por
chave, WAF e — para clientes móveis — mecanismos de *app attestation*.

---

## Logs

Logging estruturado em JSON (uma linha por evento), pronto para ingestão pelo
CloudWatch:

```json
{"timestamp":"2026-08-23T12:43:46+00:00","level":"INFO","logger":"app",
 "message":"request_handled","request_id":"f78dc3fa07204775","method":"GET",
 "path":"/health","status_code":200,"duration_ms":10.79}
```

**Registrado:** inicialização e encerramento, todas as requisições (com
`X-Request-ID` para correlação), erros de domínio, exceções não tratadas (com
traceback **apenas no log**), falhas de API Key, falhas de login e rejeições de
JWT.

**Nunca registrado:** senha, hash de senha, JWT (nem parcial), API Key ou a
`DATABASE_URL` (apenas o driver é logado).

No worker (`/ecs/contacts-email-worker`), os mesmos campos aparecem com
`correlation_id` herdado do evento — o que permite seguir uma recuperação de
senha da requisição HTTP até o `MessageId` do SES em uma única busca no
CloudWatch Logs Insights.

Use `LOG_JSON=false` no `.env` para um formato legível durante o desenvolvimento.

---

## Decisões arquiteturais

1. **SQLAlchemy 2 totalmente assíncrono** (`psycopg` async). FastAPI é async;
   manter I/O de banco bloqueante desperdiçaria o event loop. O Alembic usa a
   mesma engine async.
2. **Repositories separados dos services.** Os repositories não conhecem regra de
   negócio; os services não conhecem HTTP; as rotas não conhecem SQL. Sem
   abstrações extras (nem Unit of Work, nem repositório genérico) — o CRUD não
   justifica.
3. **Exceções de domínio + handlers globais.** Os services levantam
   `NotFoundError` / `UnauthorizedError` / `ConflictError`; um handler único
   traduz para HTTP no formato `{detail, code}`. Nenhum `try/except` de HTTP
   espalhado pelas rotas.
4. **API Key no router, não nos endpoints.** Endpoints novos em `/api/v1` já
   nascem protegidos, sem depender de o desenvolvedor lembrar da dependency.
5. **Contatos são compartilhados entre os usuários autenticados.** `created_by`
   registra a autoria (auditoria), mas a listagem não filtra por usuário — a
   especificação define `created_by` apenas como relacionamento, sem regra de
   propriedade. Para transformar em agenda pessoal, basta filtrar por
   `created_by` em `ContactRepository.list_paginated` e validar a autoria em
   `ContactService._get_or_404`.
6. **`PUT` com semântica de substituição total.** Campos ausentes viram `null`,
   como manda o verbo. O formulário Flutter sempre envia todos os campos.
7. **bcrypt direto, sem `passlib`.** Menos uma dependência intermediária e sem os
   problemas de compatibilidade conhecidos entre `passlib` e `bcrypt` 4.x. As
   senhas são limitadas a 72 bytes (limite do algoritmo) já no schema Pydantic.
8. **Testes em SQLite async.** Suíte rápida e sem dependência de infraestrutura,
   exercitando o mesmo código de produção. O CRUD real foi validado contra o
   PostgreSQL do Docker.
9. **`provider` + `ChangeNotifier` no Flutter.** Suficiente e legível para duas
   telas; adotar Bloc/Riverpod aqui seria complexidade sem retorno.
10. **E-mail fora do request HTTP.** O `forgot-password` publica um evento no
    SQS e responde `202`; um worker separado envia pelo SES. A resposta ao
    usuário é neutra e não depende do envio, então não há motivo para o request
    esperar por um serviço externo lento e falível — e a fila entrega retry e
    DLQ de graça. Detalhes em
    [Password Recovery Architecture](#password-recovery-architecture).
11. **Fila Standard, consumer idempotente.** Ordem entre e-mails não importa e
    duplicata é tolerável, então FIFO só limitaria o throughput. Em troca, o
    consumer assume entrega *at-least-once* e deduplica pelo `event_id` —
    "uma mensagem = uma execução" é uma premissa falsa que produz bug em
    produção.
12. **Uma Task Role por processo.** A API só pode publicar na fila; o worker só
    pode consumir dela e enviar da identidade SES do projeto. Uma role
    compartilhada seria mais simples e daria a cada processo permissões que ele
    não usa.

---

## Deploy na AWS

O backend está publicado na AWS em **ECS Fargate**, com **RDS PostgreSQL** e
**Application Load Balancer**. A documentação completa — decisões, comandos,
problemas encontrados e teardown — está em
[`docs/aws-deployment.md`](docs/aws-deployment.md).

```text
                            Internet
                               │  HTTP :80
                               ▼
                  ┌────────────────────────────┐
                  │  Application Load Balancer  │
                  │       contacts-alb          │
                  └────────────┬───────────────┘
                               │  HTTP :8000
                               │  health check: GET /health
                               ▼
                  ┌────────────────────────────┐
                  │     ECS Fargate             │
                  │  contacts-cluster / service │
                  │  1 task · 0,25 vCPU / 0,5GB │
                  └────────────┬───────────────┘
                               │  TCP :5432
                               ▼
                  ┌────────────────────────────┐
                  │   RDS PostgreSQL 16.15      │
                  │   db.t4g.micro · Single-AZ  │
                  └────────────────────────────┘

  Amazon ECR ───────────► ECS      imagem Docker versionada por commit
  Secrets Manager ──────► ECS      DATABASE_URL · API_KEY · JWT_SECRET_KEY
  ECS ──────────────────► CloudWatch Logs   /ecs/contacts-api
```

O mesmo cluster roda um **segundo serviço**, sem ALB e sem porta exposta, que
consome a fila de e-mails:

```text
                  ┌────────────────────────────┐
                  │     ECS Fargate             │
                  │  contacts-email-worker      │
                  │  1 task · 0,25 vCPU / 0,5GB │
                  └───────┬────────────┬───────┘
                          │            │
              SQS ◄───────┘            └──────► SES
        contacts-email-queue                  envio do e-mail
        contacts-email-dlq

  ECS ──────────────────► CloudWatch Logs   /ecs/contacts-email-worker
```

Ver [Password Recovery Architecture](#password-recovery-architecture).

### Serviços utilizados

| Serviço | Papel |
| --- | --- |
| **Amazon ECR** | registro da imagem Docker (tags `latest` e SHA do commit) |
| **Amazon ECS / AWS Fargate** | execução do container, sem gerenciar EC2 |
| **Amazon RDS PostgreSQL** | banco gerenciado, substitui o container local |
| **Application Load Balancer** | entrada pública, health check em `/health` |
| **AWS Secrets Manager** | segredos injetados no container em runtime |
| **Amazon SQS** | fila de eventos de e-mail + DLQ (`contacts-email-queue`) |
| **Amazon SES** | envio do e-mail de recuperação de senha, via `boto3` |
| **Amazon CloudWatch Logs** | logs estruturados da API e do worker |
| **IAM** | execution role + duas Task Roles com permissão mínima |
| **VPC / Security Groups** | isolamento de rede em cadeia |
| **AWS Budgets** | alertas de custo |

### Segurança de rede

Cada camada só aceita tráfego da anterior, por referência de Security Group:

```text
0.0.0.0/0  ──:80──►  contacts-alb-sg
                          └──:8000──►  contacts-ecs-sg
                                            └──:5432──►  contacts-rds-sg
```

As portas 8000 e 5432 nunca ficam expostas à Internet, e o RDS tem
`PubliclyAccessible=false`.

### A mesma imagem nos dois ambientes — e nos dois processos

Nenhuma linha da aplicação foi alterada para o deploy. A diferença é só
configuração:

```text
                    MESMA IMAGEM DOCKER
                            │
        ┌───────────────────┴───────────────────┐
        │                                       │
   Local (compose)                        AWS (ECS Fargate)
   DATABASE_URL → db:5432                 DATABASE_URL → RDS (Secrets Manager)
   APP_ENV=development                    APP_ENV=production
   CORS_ORIGINS=*                         CORS_ORIGINS=http://localhost:5555
   ~/.aws montado read-only               IAM Task Role
```

A **mesma imagem** também serve os dois processos — só o comando muda:

```text
API     → uvicorn app.main:app --host 0.0.0.0 --port 8000
Worker  → python -m worker.email_worker
```

Manter duas imagens quase idênticas dobraria build, push, armazenamento no ECR
e superfície de patch de segurança, sem nenhum ganho.

### Apontar o Flutter para a AWS

No **PowerShell** (terminal padrão no Windows) a continuação de linha é a
crase, não a barra invertida:

```powershell
cd frontend
flutter run -d chrome --web-port=5555 `
  --dart-define=API_BASE_URL=http://<dns-do-alb> `
  --dart-define=API_KEY=<valor de contacts/api-key>
```

Bash / Git Bash:

```bash
cd frontend
flutter run -d chrome --web-port=5555 \
  --dart-define=API_BASE_URL=http://<dns-do-alb> \
  --dart-define=API_KEY=<valor de contacts/api-key>
```

A porta `5555` importa: em `APP_ENV=production` a API recusa `CORS_ORIGINS=*`,
e a origem liberada é exatamente `http://localhost:5555`.

### Credenciais do ambiente AWS

O usuário do ambiente AWS **não é o mesmo** do ambiente local: são bancos
diferentes. O admin da AWS foi criado por uma task ECS com senha gerada
aleatoriamente e guardada no Secrets Manager — a senha que você escolheu no
`docker compose` não funciona aqui.

```bash
export AWS_PROFILE=contacts-lab AWS_DEFAULT_REGION=us-east-2

# API Key (para o --dart-define acima)
aws secretsmanager get-secret-value --secret-id contacts/api-key --query SecretString --output text

# e-mail e senha do admin
aws secretsmanager get-secret-value --secret-id contacts/admin-bootstrap --query SecretString --output text
```

Para definir credenciais suas, atualize o secret e rode a task de bootstrap de
novo — veja [`docs/aws-deployment.md`](docs/aws-deployment.md#usuário-admin).

### Custo e teardown

A infraestrutura custa **~US$ 50–58/mês** com tudo ligado. ALB e RDS cobram por
hora mesmo ociosos.

Para remover tudo:

```bash
bash infra/aws-teardown.sh
```

### O que ainda não foi feito

- **HTTPS** — o endpoint é HTTP. Próximo passo: ACM + listener :443 e redirect.
- **CI/CD** — o deploy é manual, propositalmente. A automação virá com GitHub
  Actions autenticando por **OIDC**, sem access key estática no repositório.
- **Infra como código** — tudo foi criado por CLI para entender cada recurso;
  Terraform ou CDK é a evolução natural.

---

## Solução de problemas

**`docker compose up` falha com "port is already allocated"**
Alguma coisa já usa a porta 8000 ou 5432. Crie um `.env` na raiz e mude:
`API_PORT=8001` ou `POSTGRES_PORT=5433`. Se mudar a porta da API, rode o Flutter
com `--dart-define=API_BASE_URL=http://localhost:8001`.

**`env file ./backend/.env not found`**
Você pulou o passo 2. Rode `cp backend/.env.example backend/.env`.

**O app abre mas o login dá "Não foi possível conectar"**
Verifique se a API está no ar: http://localhost:8000/health. Se você estiver no
**emulador Android**, confirme que o app está usando `10.0.2.2` (é o padrão).

**Login retorna "E-mail ou senha inválidos" com o usuário recém-criado**
Confirme que o usuário foi criado *neste* banco: `docker compose exec db psql -U
postgres -d contacts -c "SELECT id, email FROM users;"`. Se você rodou
`docker compose down -v`, o banco foi apagado e é preciso criar o usuário de novo.

**`flutter run` diz que não encontra o `pubspec.yaml`**
Você está na raiz. Rode `cd frontend` antes.

**Build do Windows desktop falha pedindo symlink / Developer Mode**
Habilite o Modo do Desenvolvedor: `start ms-settings:developers`. Web e Android
não têm essa exigência.

**Mudei código Python e nada mudou**
Reconstrua a imagem: `docker compose up -d --build api`.

---

## Git

O `.gitignore` cobre Python, Flutter, IDEs e temporários. **Não são
versionados:** `.env`, senhas, `JWT_SECRET_KEY`, `API_KEY` real, credenciais do
PostgreSQL, `.venv/`, `__pycache__/`, `build/`, `.dart_tool/`, `.idea/`.

Apenas os arquivos `.env.example` — com valores de exemplo — vão para o
repositório.
