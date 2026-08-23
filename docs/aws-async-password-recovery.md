# Recuperação de senha assíncrona — SQS + SES

Documento de arquitetura da funcionalidade "Esqueci minha senha" do projeto
Contacts. Escrito para ser lido em cinco minutos e explicado em uma entrevista
técnica.

---

## Índice

- [O problema](#o-problema)
- [A solução](#a-solução)
- [Por que uma fila](#por-que-uma-fila)
- [Fluxo completo](#fluxo-completo)
- [Contrato do evento](#contrato-do-evento)
- [Producer — FastAPI](#producer--fastapi)
- [A fila e a DLQ](#a-fila-e-a-dlq)
- [Consumer — worker Python](#consumer--worker-python)
- [At-least-once e idempotência](#at-least-once-e-idempotência)
- [Visibility timeout](#visibility-timeout)
- [Amazon SES](#amazon-ses)
- [Segurança do reset](#segurança-do-reset)
- [Rate limiting](#rate-limiting)
- [IAM — least privilege](#iam--least-privilege)
- [Observabilidade](#observabilidade)
- [Inventário de recursos](#inventário-de-recursos)
- [Custos](#custos)
- [Limitações assumidas](#limitações-assumidas)
- [Teardown](#teardown)

---

## O problema

Enviar o e-mail de recuperação de senha **dentro** do request HTTP acopla a
disponibilidade da API à disponibilidade do provedor de e-mail.

Se `POST /auth/forgot-password` chamasse o SES diretamente:

| Problema | Consequência |
| --- | --- |
| O SES demora ou está instável | A requisição do Flutter fica pendurada |
| O SES falha | O usuário vê erro, mesmo com o token já gravado no banco |
| Retry | Teria que ser feito na thread do request, ou não existiria |
| Escala | Um pico de solicitações ocupa workers do Uvicorn esperando I/O |
| Evolução | Trocar o provedor de e-mail exige mexer no endpoint |

A resposta ao usuário não depende do e-mail ter saído — ela é a mesma mensagem
neutra em qualquer caso. Então **não há motivo para o request esperar o envio**.

---

## A solução

```text
FastAPI  →  Amazon SQS  →  Worker Python  →  Amazon SES  →  E-mail
```

A API faz o que é síncrono e barato (gerar o código, gravar o hash, publicar o
evento) e responde `202 Accepted`. O envio, que é lento e falível, acontece
depois, em outro processo, com retry automático da fila.

Este é o padrão **producer → queue → consumer → serviço externo**.

---

## Por que uma fila

| Ganho | Como aparece aqui |
| --- | --- |
| **Desacoplamento** | A API não conhece o SES. Trocar por SendGrid muda só o worker. |
| **Tempo de resposta** | O `202` sai em milissegundos; o SES leva o tempo dele. |
| **Resiliência** | SES fora do ar não derruba o `forgot-password`. |
| **Retry** | Nativo do SQS: mensagem não confirmada volta a ficar visível. |
| **Isolamento de falha** | Mensagem defeituosa vai para a DLQ sem travar a fila. |
| **Escala independente** | Worker e API escalam separados; um pico de e-mail não consome capacidade da API. |
| **Buffer** | A fila absorve rajadas que o SES (1 msg/s no sandbox) não aguentaria. |

### Standard, não FIFO

A fila é **Standard**. FIFO só se justifica quando a ordem entre mensagens
importa ou quando duplicatas são inaceitáveis. Aqui:

- **Ordem**: irrelevante. Cada e-mail é independente; dois pedidos do mesmo
  usuário já são resolvidos no banco, onde o token mais recente invalida o
  anterior.
- **Duplicata**: tolerável. O pior caso é o usuário receber o mesmo código duas
  vezes.

Em troca, a Standard entrega throughput praticamente ilimitado e custa menos.
FIFO limitaria a 300 msg/s (3.000 com batch) sem nenhum benefício real.

---

## Fluxo completo

### Solicitação

```text
Flutter
   │  POST /api/v1/auth/forgot-password  { "email": "..." }
   │  header: X-API-Key   (sem JWT — o usuário perdeu o acesso)
   ▼
FastAPI
   ├── rate limiting (IP e e-mail)
   ├── localiza o usuário
   │      └── não existe? responde igual e PARA aqui (sem evento, sem token)
   ├── invalida tokens anteriores ainda ativos
   ├── gera código de 6 dígitos com `secrets`
   ├── grava HMAC-SHA256(código) no RDS  ← nunca o código
   ├── publica PasswordResetRequestedEvent no SQS
   └── responde 202 com mensagem neutra
                    │
                    ▼
              contacts-email-queue
                    │
                    ▼
              Worker Python (ECS)
                    ├── valida o payload contra o schema Pydantic
                    ├── checa idempotência pelo event_id
                    ├── envia via SES (boto3)
                    └── DeleteMessage  ← só após sucesso
                    │
                    ▼
                 Amazon SES
                    │
                    ▼
                   E-mail
```

### Redefinição

```text
Flutter
   │  POST /api/v1/auth/reset-password
   │  { "email": "...", "code": "483921", "new_password": "..." }
   ▼
FastAPI
   ├── localiza o usuário          ─┐
   ├── busca o token ativo          │  qualquer falha aqui devolve
   ├── verifica expiração           │  exatamente o mesmo erro:
   ├── verifica attempt_count       │  400 invalid_reset_code
   ├── incrementa attempt_count     │
   ├── compara HMAC (tempo const.) ─┘
   ├── aplica bcrypt na nova senha
   ├── marca used_at (uso único)
   └── invalida tokens restantes
```

---

## Contrato do evento

Todo evento carrega um envelope comum, definido em
[`app/events/schemas.py`](../backend/app/events/schemas.py) e validado pelos
**dois** lados — a API antes de publicar, o worker ao consumir.

```json
{
  "event_type": "password_reset_requested",
  "event_version": 1,
  "event_id": "3fa85f64-5717-4562-b3fc-2c963f66afa6",
  "created_at": "2026-08-23T18:00:00Z",
  "correlation_id": "a1b2c3d4e5f6",
  "user_id": 123,
  "email": "usuario@email.com",
  "user_name": "Mauricio",
  "reset_code": "483921",
  "expires_at": "2026-08-23T18:15:00Z",
  "expires_in_minutes": 15
}
```

| Campo | Para quê |
| --- | --- |
| `event_type` | Roteamento no worker |
| `event_version` | Evolução do schema sem quebrar consumidores antigos |
| `event_id` | **Chave de idempotência** do consumer |
| `created_at` | Auditoria e medição de latência fim a fim |
| `correlation_id` | Rastreio distribuído no CloudWatch |

O schema usa `extra="forbid"`: um campo inesperado é rejeitado em vez de
ignorado em silêncio.

### O código no payload — a decisão mais discutível

O código em texto puro trafega na mensagem. Isso foi avaliado, não esquecido.

Alternativas consideradas:

| Alternativa | Por que não |
| --- | --- |
| Worker busca o código no banco | Impossível: o banco só guarda o HMAC, por design |
| Cifrar o código com KMS no payload | Ganho marginal sobre SSE-SQS; adiciona chave KMS (~US$ 1/mês), permissão de decrypt e mais uma dependência |
| Enviar link em vez de código | O token continua trafegando; só muda o formato |

**O código precisa chegar ao usuário, e a única via é o e-mail.** Ele tem que
existir em algum lugar no caminho até o SES. As mitigações aplicadas:

- **SSE-SQS habilitado** — criptografia em repouso com chave gerenciada pela
  AWS, sem custo;
- **retenção de 24h** na fila (o padrão são 4 dias) — o código expira em 15
  minutos, uma mensagem mais velha que isso é lixo;
- **IAM least privilege** — só duas roles podem ler ou escrever na fila;
- **TLS** em todas as chamadas de API da AWS;
- **o código nunca aparece em log** — nem na API, nem no worker;
- **expiração de 15 min, uso único e limite de tentativas** limitam o valor do
  código mesmo se ele vazasse.

O que **nunca** entra no payload: senha, `password_hash`, JWT, API Key,
credencial AWS, `DATABASE_URL`. Há um teste automatizado que garante isso
(`test_event_payload_carries_no_secret`).

---

## Producer — FastAPI

[`app/services/password_reset_service.py`](../backend/app/services/password_reset_service.py)

O `boto3` é síncrono. Chamá-lo direto dentro de uma corrotina bloquearia o
event loop durante todo o round-trip com o SQS — travando **todas** as outras
requisições da task. Por isso a publicação passa por `asyncio.to_thread`:

```python
async def publish_event_async(self, event: EventEnvelope) -> str:
    return await asyncio.to_thread(self.publish_event, event)
```

Se o `SendMessage` falhar, o erro **propaga** (500). O token já está no banco,
mas o e-mail nunca sairia — responder `202` nesse caso seria mentir para o
usuário.

Nenhuma chamada `boto3` vive em endpoint ou service: tudo passa por
[`app/integrations/aws/`](../backend/app/integrations/aws/), que centraliza
região, retry, timeout e é o único ponto a mockar nos testes.

---

## A fila e a DLQ

```text
contacts-email-queue
        │
        │ 3 entregas sem DeleteMessage
        ▼
contacts-email-dlq
```

| Atributo | Valor | Por quê |
| --- | --- | --- |
| Tipo | Standard | Ordem não importa; duplicata é tolerável |
| `VisibilityTimeout` | 60s | Ver [Visibility timeout](#visibility-timeout) |
| `ReceiveMessageWaitTimeSeconds` | 20s | Long polling: menos chamadas vazias, menos custo, menor latência |
| `MessageRetentionPeriod` | 86.400s (1 dia) | O código expira em 15 min; guardar 4 dias (padrão) não serve para nada |
| `SqsManagedSseEnabled` | true | Criptografia em repouso, sem custo |
| `maxReceiveCount` | 3 | Duas retentativas cobrem falha transitória; a terceira indica problema real |
| DLQ `MessageRetentionPeriod` | 1.209.600s (14 dias) | Máximo: dá tempo de investigar |

### Por que 3, e não 5 ou 10

Falhas do SES se dividem em duas categorias:

- **transitórias** (throttling, timeout, indisponibilidade momentânea) — quase
  sempre passam na segunda tentativa;
- **permanentes** (endereço não verificado no sandbox, identidade removida,
  payload inválido) — nunca vão passar.

Com `maxReceiveCount=3`, uma falha transitória tem duas chances e uma
permanente chega à DLQ em ~2 minutos, em vez de ficar circulando. A mensagem
não é perdida: ela fica na DLQ por 14 dias, disponível para inspeção e
reprocessamento via *redrive*.

O worker **nunca apaga** uma mensagem que não conseguiu processar — nem quando
o payload é claramente inválido. Apagar esconderia o defeito; deixar o redrive
levar para a DLQ o preserva.

---

## Consumer — worker Python

[`backend/worker/email_worker.py`](../backend/worker/email_worker.py)

```text
receive_message (long polling 20s)
        │
        ├── parse + validação Pydantic
        │        └── falhou? não apaga → DLQ
        │
        ├── event_id já processado?
        │        └── sim → apaga (duplicata) e segue
        │
        ├── envia pelo SES
        │        └── falhou? não apaga + encurta visibility → retry
        │
        ├── registra o event_id como processado
        └── DeleteMessage
```

O worker roda como **serviço ECS separado**, mas usa a **mesma imagem Docker**
da API — só o comando muda:

```text
API     → uvicorn app.main:app --host 0.0.0.0 --port 8000
Worker  → python -m worker.email_worker
```

Duas imagens quase idênticas dobrariam build, push, armazenamento no ECR e
superfície de patch de segurança, sem nenhum ganho.

Compartilha com a API — sem duplicação — configuração (`app.core.config`),
logging (`app.core.logging`), schemas de evento (`app.events`) e integração AWS
(`app.integrations.aws`).

### Encerramento gracioso

O ECS envia `SIGTERM` e espera 30s antes do `SIGKILL`. O worker trata o sinal,
termina o lote em andamento e sai. Mensagens não confirmadas simplesmente
voltam a ficar visíveis — nada se perde num deploy.

---

## At-least-once e idempotência

O SQS Standard garante entrega **at-least-once**. A premissa

```text
uma mensagem = exatamente uma execução
```

é **falsa**, e o consumer é projetado assumindo isso. Uma mensagem pode chegar
duas vezes quando:

- o `DeleteMessage` falha *depois* de o SES ter aceitado o envio;
- o processamento passa do visibility timeout;
- o SQS duplica internamente (é raro, mas é parte do contrato do Standard);
- uma task é substituída em pleno processamento.

A proteção é um cache TTL em memória indexado pelo `event_id`
([`worker/idempotency.py`](../backend/worker/idempotency.py)), registrado
**somente após o sucesso confirmado**.

| Cobre | Não cobre |
| --- | --- |
| Reentrega para a mesma task dentro do TTL (1h) — o caso dominante | Duas tasks do worker em paralelo |
| Redeploy sem drenar a fila | Reentrega depois do TTL |

Com `desired-count=1` — a configuração deste laboratório — nenhum dos dois
casos descobertos ocorre.

**Para escalar o worker horizontalmente**, a evolução é trocar o cache por uma
deduplicação durável: DynamoDB com
`ConditionExpression: attribute_not_exists(event_id)` e TTL nativo é o caminho
mais direto; uma tabela no PostgreSQL já existente com `INSERT` sob constraint
única também resolve.

O custo de uma falha aqui é conhecido e pequeno: o usuário recebe o mesmo
e-mail duas vezes, com o mesmo código. Não há efeito colateral destrutivo —
enviar e-mail é uma operação quase idempotente por natureza. Foi essa análise
de impacto que justificou não adicionar um serviço só para deduplicar.

---

## Visibility timeout

```text
worker recebe a mensagem
        │
        ▼
mensagem fica invisível por 60s
        │
        ├── sucesso → DeleteMessage
        │
        └── falha   → ChangeMessageVisibility(10s) → volta à fila
```

### O read timeout do cliente precisa acompanhar o long polling

Com `WaitTimeSeconds=20`, o SQS **segura a conexão HTTP aberta por até 20
segundos** esperando uma mensagem aparecer. Um `read_timeout` de 15s no
botocore faz toda chamada a uma fila vazia estourar: o worker registra
`ReadTimeoutError` a cada poll e nunca recebe nada.

Foi exatamente o que aconteceu no primeiro deploy — e não apareceu no teste
local porque lá a fila nunca estava vazia. Por isso o cliente do SQS usa um
timeout próprio, derivado da configuração:

```python
read_timeout = max(15, sqs_wait_time_seconds + 10)
```

O cliente do SES mantém os 15s. Há teste de regressão
(`test_sqs_read_timeout_exceeds_long_polling_wait`).

---

**60 segundos** de visibility timeout vêm de:

| Componente | Tempo |
| --- | --- |
| `connect_timeout` do botocore | 5s |
| `read_timeout` do botocore (SES) | 15s |
| Tentativas (retry `standard`, máx. 3) | até 45s |
| Margem para parse e logging | ~15s |

O pior caso realista de um `SendEmail` — três tentativas estourando o read
timeout — cabe folgadamente em 60s.

Curto demais, a mensagem seria reentregue **enquanto ainda está sendo
processada**, gerando e-mail duplicado. Longo demais, uma falha genuína
demoraria muito para ser retentada. Em vez de esperar os 60s após uma falha
conhecida, o worker chama `ChangeMessageVisibility(10)` e antecipa a
reentrega — retry rápido sem virar *busy loop*.

---

## Amazon SES

Integração via **boto3** (API `sesv2`), não SMTP. Motivos:

| SDK (boto3) | SMTP |
| --- | --- |
| Autenticação pela IAM Task Role | Credencial SMTP para guardar e rotacionar |
| Erro tipado (`botocore.exceptions`) | Código SMTP numérico |
| `MessageId` para correlacionar no CloudWatch | Sem identificador utilizável |
| Sem porta de saída extra no SG | Precisa de 587/465 liberada |

### Sandbox

A conta está em **sandbox** (`ProductionAccessEnabled: false`):

| Limite | Valor |
| --- | --- |
| Destinatários | **Somente endereços/domínios verificados** |
| Envios em 24h | 200 |
| Taxa máxima | 1 mensagem/segundo |

**Nada disso muda a arquitetura.** O sandbox é uma restrição de *destinatário*,
não de desenho: a fila, o worker, o retry, a DLQ e a idempotência funcionam
exatamente igual. Sair do sandbox é preencher um formulário de suporte — não
foi feito automaticamente, e não é necessário para o laboratório.

O limite de 1 msg/s, aliás, é mais um argumento a favor da fila: sem ela, um
pico de solicitações estouraria o throttling do SES dentro do request HTTP.

Identidades verificadas neste ambiente:

| Endereço | Papel |
| --- | --- |
| `mauricio.andrade46@gmail.com` | Remetente (`SES_SENDER_EMAIL`) |
| `mau.explorer@gmail.com` | Destinatário de teste — obrigatório no sandbox |

Não há domínio próprio disponível, então a verificação é por endereço. Com um
domínio, o caminho seria verificá-lo com DKIM e usar `no-reply@dominio`.

### O e-mail

Assunto: **Recuperação de senha**. Corpo em texto e HTML, com nome, código e
prazo — nada além disso. Sem link, sem dado pessoal extra, sem nada que sirva
de material para phishing caso a caixa de entrada seja comprometida.

---

## Segurança do reset

### Geração do código

`secrets.randbelow(10)` por dígito — CSPRNG do sistema operacional.
**Nunca `random`**: o Mersenne Twister é previsível a partir de algumas saídas
observadas, o que tornaria os códigos futuros deriváveis.

`randbelow` também evita o viés de módulo que `randint() % 10` introduziria.

**Código de 6 dígitos, não link com token longo.** O app Flutter digita o valor
numa tela de reset; um deep link exigiria configurar esquema de URL ou
universal links em cada plataforma, sem ganho real de segurança para o MVP. A
entropia menor (10⁶) é compensada por expiração curta, limite de tentativas e
rate limiting — as três juntas tornam a força bruta inviável.

### Armazenamento

O banco **nunca** vê o código. Guarda:

```python
HMAC-SHA256(key=pepper, msg=f"{user_id}:{code}")
```

Por que HMAC e não SHA-256 puro, como o handoff sugeria: um código de 6 dígitos
tem apenas 10⁶ possibilidades. Uma tabela de SHA-256 para todos eles é gerada
em segundos — se o banco vazasse, todo token pendente estaria comprometido. Com
HMAC o atacante também precisa do **pepper**, que vive no Secrets Manager e
nunca no banco.

O `user_id` entra na mensagem para vincular o hash ao usuário: um código válido
de uma conta não serve para outra, mesmo por colisão. Há teste para isso
(`test_code_of_one_user_does_not_work_for_another`).

A comparação usa `hmac.compare_digest` — tempo constante, resistente a timing
attack.

### Camadas de proteção

| Regra | Onde | Configuração |
| --- | --- | --- |
| Expiração | `expires_at` | `PASSWORD_RESET_EXPIRE_MINUTES=15` |
| Uso único | `used_at` | Marcado no sucesso; nunca reutilizável |
| Limite de tentativas | `attempt_count` | `PASSWORD_RESET_MAX_ATTEMPTS=5` |
| Invalidação de anteriores | `invalidate_active_for_user` | Só o pedido mais recente vale |
| Rate limiting | Ver seção abaixo | Por IP e por e-mail |

O `attempt_count` é incrementado **e commitado antes** da comparação do código.
Sem isso, um atacante poderia abortar a conexão após cada palpite errado e
nunca gastar tentativas.

Ao estourar o limite o token para de funcionar, **mesmo dentro do prazo e mesmo
com o código correto** — testado em `test_code_stops_working_after_max_attempts`.

### Resposta neutra (anti-enumeração)

`POST /auth/forgot-password` responde **exatamente a mesma coisa** — mesmo
status, mesmo corpo — para e-mail cadastrado e não cadastrado:

```json
{ "message": "Se o e-mail estiver cadastrado, enviaremos as instruções para recuperação da senha." }
```

Sem isso, o endpoint viraria um oráculo de e-mails cadastrados — um atacante
descobriria quem tem conta simplesmente comparando respostas.

O mesmo vale para `reset-password`: código errado, expirado, já usado,
tentativas esgotadas e usuário inexistente devolvem **um único erro**,
`400 invalid_reset_code`. O motivo real vai para o log, não para o cliente.

### Hashing da senha

`bcrypt`, exatamente o mesmo `hash_password()` do login e do cadastro. **Não
existe um segundo padrão de hashing na aplicação** — um caminho alternativo
seria uma porta dos fundos com garantias diferentes.

### Autenticação dos endpoints

```text
API Key  +  código de recuperação
```

Os dois endpoints exigem `X-API-Key` (protegendo o mesmo perímetro do resto da
API) e **não exigem JWT** — o usuário perdeu o acesso à conta, é justamente por
isso que está aqui.

### JWTs emitidos antes da troca — limitação assumida

**Os JWTs emitidos antes da alteração de senha continuam válidos até
expirarem** (`JWT_EXPIRE_MINUTES=60`).

A aplicação usa JWT stateless, sem revogação. Implementar blacklist exigiria
armazenamento compartilhado consultado a cada requisição (Redis/DynamoDB), o
que trocaria a principal vantagem do JWT — validação sem I/O — por uma
dependência nova em todo request autenticado.

Para o MVP, a janela de exposição é de no máximo 60 minutos, e apenas para
quem já tinha um token válido. Registrado como decisão consciente, não como
descuido. O caminho correto em produção seria um claim `password_changed_at` no
token comparado com a coluna equivalente no usuário — sem I/O extra, invalidando
tokens antigos na hora.

---

## Rate limiting

Três camadas, nenhuma exigindo serviço AWS novo:

| Camada | Escopo | Limite | Resposta ao estourar |
| --- | --- | --- | --- |
| 1. Janela deslizante em memória | Por IP | 10 / 15 min | `429 rate_limited` |
| 2. Janela deslizante em memória | Por e-mail | 3 / 15 min | **`202` neutro**, sem publicar |
| 3. Contagem no PostgreSQL | Por usuário | 3 / 15 min | **`202` neutro**, sem publicar |

### Por que o limite por e-mail não devolve 429

Um `429` só para e-mails cadastrados seria **exatamente o oráculo de enumeração
que a resposta neutra existe para evitar**. O atacante mandaria 4 requisições
por e-mail e leria a resposta: `429` = existe, `202` = não existe.

Por isso o estouro por e-mail mantém a resposta neutra e apenas deixa de
publicar o evento. O `429` fica reservado ao limite por **IP**, que não depende
do e-mail informado e portanto não vaza nada. Há teste cobrindo os dois
comportamentos.

### A camada 3 existe porque as camadas 1 e 2 são por processo

O limitador em memória vive no processo da task. Com `desired-count=1` isso
equivale a um limite global; com N tasks, o limite efetivo vira N × limite, e
ele zera a cada restart.

A camada 3 conta no próprio PostgreSQL quantos tokens já foram emitidos para
aquele usuário na janela. É durável e compartilhada por todas as tasks. Só
funciona para usuários existentes — o que é suficiente, porque é justamente
neles que o abuso causaria envio de e-mail.

### O que seria correto em produção

| Opção | Custo | Por que não agora |
| --- | --- | --- |
| ElastiCache Redis | ~US$ 12/mês | Serviço novo; item 14 do handoff pede autorização |
| DynamoDB com TTL | ~US$ 0 (on-demand, volume baixo) | Serviço novo |
| AWS WAF rate-based rule no ALB | ~US$ 6/mês + US$ 1/regra | Serviço novo |

Nenhum foi criado. **Se quiser qualquer um deles, é só pedir** — a troca é
localizada em [`app/core/rate_limit.py`](../backend/app/core/rate_limit.py).

---

## IAM — least privilege

Nenhuma credencial AWS estática existe no código, na imagem ou na Task
Definition. O `boto3` resolve a cadeia padrão sozinho:

```text
local  →  profile contacts-lab em ~/.aws (montado read-only no compose)
ECS    →  IAM Task Role, via endpoint de credenciais do container
```

Antes desta etapa o projeto **não tinha Task Role** — a aplicação só falava com
o PostgreSQL. Agora existem duas, uma por processo:

### `contacts-api-task-role`

```json
{
  "Effect": "Allow",
  "Action": "sqs:SendMessage",
  "Resource": "arn:aws:sqs:us-east-2:789223369152:contacts-email-queue"
}
```

Uma ação, um recurso. A API **não pode** ler a fila, apagar mensagens nem
enviar e-mail — não precisa.

### `contacts-email-worker-task-role`

```json
[
  {
    "Effect": "Allow",
    "Action": [
      "sqs:ReceiveMessage",
      "sqs:DeleteMessage",
      "sqs:ChangeMessageVisibility",
      "sqs:GetQueueAttributes"
    ],
    "Resource": "arn:aws:sqs:us-east-2:789223369152:contacts-email-queue"
  },
  {
    "Effect": "Allow",
    "Action": "ses:SendEmail",
    "Resource": "arn:aws:ses:us-east-2:789223369152:identity/*",
    "Condition": {
      "StringEquals": { "ses:FromAddress": "mauricio.andrade46@gmail.com" }
    }
  }
]
```

O worker **não pode** publicar na fila (não é producer) nem enviar de outra
identidade que não a do projeto.

#### Por que `identity/*` com condição, e não o ARN do remetente

A primeira versão restringia o `Resource` ao ARN da identidade do remetente.
Parecia mais restritivo — e falhou em produção:

```text
AccessDeniedException: User '.../contacts-email-worker-task-role' is not
authorized to perform 'ses:SendEmail' on resource
'arn:aws:ses:us-east-2:...:identity/mau.explorer@gmail.com'
```

O SES autoriza contra **todas as identidades envolvidas na chamada**, não só a
do remetente. Como no sandbox o destinatário também é uma identidade
verificada da conta, ele entra na avaliação — e o destinatário muda a cada
e-mail, então listá-lo no `Resource` nunca generalizaria.

A condição `ses:FromAddress` preserva a restrição que de fato importa — **o
worker não consegue enviar em nome de outro remetente** — sem depender de quem
recebe. É o padrão idiomático para esse caso.

Vale registrar que uma policy mais estreita não é automaticamente melhor: esta
era estreita na dimensão errada.

### Segredos que o worker não recebe

A Task Definition do worker **não referencia nenhum secret**. Ele não valida
API Key nem assina JWT, então `API_KEY` e `JWT_SECRET_KEY` nunca entram no
container — nem como variável de ambiente injetada pelo ECS.

Isso exigiu um ajuste: em `APP_ENV=production` a aplicação se recusa a subir
sem esses dois segredos, uma trava proposital contra publicar a API com
configuração de desenvolvimento. A variável `APP_ROLE` (`api` | `worker`)
delimita a trava ao processo que de fato usa os segredos. Com
`APP_ROLE=worker`, o container sobe sem eles.

Alternativa descartada: passar os secrets ao worker "porque é a mesma imagem".
Funcionaria, e daria à chave de assinatura de JWT um segundo lugar onde vazar,
em troca de nada.

Nenhuma das duas recebeu `AdministratorAccess`, nem policy com `Resource: "*"`,
nem wildcard de ação (`sqs:*`, `ses:*`).

A **Execution Role** continua sendo a `contacts-ecs-task-execution-role` que já
existia — ela puxa a imagem do ECR e escreve no CloudWatch, e é uma
responsabilidade diferente da Task Role, que é o que a *aplicação* pode fazer.

---

## Observabilidade

### Correlation ID

```text
HTTP Request  →  FastAPI  →  SQS  →  Worker  →  SES
      └──────────── mesmo correlation_id ───────────┘
```

O middleware da API gera (ou aproveita o `X-Request-ID` recebido) um
identificador, armazena num `ContextVar` e o inclui no evento publicado. O
worker lê o campo do evento e o instala no próprio contexto. O `JsonFormatter`
carimba **todo** log emitido, sem que nenhuma função precise passar o id
adiante.

Resultado: uma única busca no CloudWatch Logs Insights reconstrói a operação
inteira, atravessando dois log groups.

```sql
fields @timestamp, @logStream, message, event_id, ses_message_id
| filter correlation_id = 'a1b2c3d4e5f6'
| sort @timestamp asc
```

### Eventos registrados

| Log group | Evento |
| --- | --- |
| `/ecs/contacts-api` | `password_reset_requested` |
| `/ecs/contacts-api` | `password_reset_requested_ignored` (usuário inexistente/inativo) |
| `/ecs/contacts-api` | `password_reset_rate_limited` (com `scope`: ip / email / user_db) |
| `/ecs/contacts-api` | `sqs_message_published` |
| `/ecs/contacts-api` | `password_reset_completed` / `password_reset_failed` (com `reason`) |
| `/ecs/contacts-email-worker` | `worker_started` / `worker_stopped` |
| `/ecs/contacts-email-worker` | `sqs_message_received` (com `receive_count`) |
| `/ecs/contacts-email-worker` | `ses_email_sent` / `password_reset_email_sent` |
| `/ecs/contacts-email-worker` | `event_processing_failed` |
| `/ecs/contacts-email-worker` | `sqs_message_returned_for_retry` |
| `/ecs/contacts-email-worker` | `sqs_message_invalid` (caminho da DLQ) |
| `/ecs/contacts-email-worker` | `event_skipped_duplicate` (idempotência atuando) |

### O que nunca é registrado

```text
código de recuperação
senha
password_hash
JWT
API Key
DATABASE_URL
corpo da mensagem SQS
```

O corpo da mensagem fica fora do log **justamente por conter o código** — só o
`MessageId` e o `event_id` aparecem.

### Métricas do SQS para acompanhar

| Métrica | O que indica |
| --- | --- |
| `NumberOfMessagesSent` | A API está publicando |
| `NumberOfMessagesReceived` | O worker está consumindo |
| `NumberOfMessagesDeleted` | Os envios estão sendo confirmados |
| `ApproximateNumberOfMessagesVisible` | Backlog — se cresce, o worker não dá conta |
| `ApproximateAgeOfOldestMessage` | Latência da fila; o melhor sinal de alarme |
| `ApproximateNumberOfMessagesVisible` **na DLQ** | **Deveria ser sempre 0** — qualquer valor exige investigação |

---

## Inventário de recursos

| Recurso | Nome / Identificador |
| --- | --- |
| Fila SQS | `contacts-email-queue` |
| URL | `https://sqs.us-east-2.amazonaws.com/789223369152/contacts-email-queue` |
| ARN | `arn:aws:sqs:us-east-2:789223369152:contacts-email-queue` |
| DLQ | `contacts-email-dlq` |
| ARN da DLQ | `arn:aws:sqs:us-east-2:789223369152:contacts-email-dlq` |
| Identidade SES (remetente) | `mauricio.andrade46@gmail.com` |
| Identidade SES (destinatário de teste) | `mau.explorer@gmail.com` |
| Task Role da API | `contacts-api-task-role` |
| Task Role do worker | `contacts-email-worker-task-role` |
| Task Definition do worker | `contacts-email-worker` |
| ECS Service do worker | `contacts-email-worker` |
| Log group do worker | `/ecs/contacts-email-worker` |
| Migration | `0002_password_reset_tokens` |

---

## Custos

| Recurso | Custo/mês | Observação |
| --- | --- | --- |
| SQS | **US$ 0** | 1 milhão de requisições grátis/mês, para sempre. O long polling reduz ainda mais a contagem. |
| SES | **US$ 0** | Volume do laboratório fica dentro da franquia |
| Worker Fargate (0.25 vCPU / 0.5 GB, 24/7) | **~US$ 9** | Único custo relevante desta etapa |
| CloudWatch Logs | ~US$ 0 | Retenção de 7 dias, volume baixo |

`desired_count = 1`, sem autoscaling — não faz sentido para uma fila que recebe
alguns eventos por dia.

### Reduzir custo sem destruir

```bash
# zera o worker (a fila retém as mensagens por 24h)
aws ecs update-service --cluster contacts-cluster --service contacts-email-worker \
  --desired-count 0 --profile contacts-lab --region us-east-2
```

---

## Limitações assumidas

Explicitadas porque **saber o que não foi resolvido é parte do desenho**:

1. **JWTs anteriores continuam válidos** após a troca de senha (até 60 min).
   Justificativa e solução em [Segurança do reset](#segurança-do-reset).
2. **Idempotência em memória** — cobre uma task; múltiplas exigiriam
   deduplicação durável.
3. **Rate limiting por processo** nas camadas 1 e 2 — a camada 3 (banco)
   compensa para usuários existentes.
4. **SES em sandbox** — só envia para endereços verificados. Não afeta a
   arquitetura.
5. **Sem emulador local de SQS/SES** — o ambiente local usa os serviços AWS
   reais do laboratório. LocalStack resolveria, ao custo de mais uma
   dependência para manter em paridade com o comportamento real.

   **Consequência prática, descoberta no teste de integração:** o worker do
   `docker compose` consome a **mesma fila** do worker no ECS. Os dois
   competem, e cada mensagem vai para um deles — não para os dois. Um
   `receive_count` alto sem explicação é o sintoma. Rode
   `docker compose stop worker` antes de testar o fluxo na AWS, ou aponte o
   ambiente local para uma fila separada via `SQS_EMAIL_QUEUE_URL`.
6. **Sem alarme no CloudWatch** para profundidade da DLQ — as métricas existem,
   o alarme não foi criado. Seria uma linha de `put-metric-alarm`.

---

## Teardown

```bash
export AWS_PROFILE=contacts-lab AWS_DEFAULT_REGION=us-east-2

# 1. Service do worker (zerar antes de apagar)
aws ecs update-service --cluster contacts-cluster --service contacts-email-worker --desired-count 0
aws ecs delete-service --cluster contacts-cluster --service contacts-email-worker --force

# 2. Filas
aws sqs delete-queue --queue-url https://sqs.us-east-2.amazonaws.com/789223369152/contacts-email-queue
aws sqs delete-queue --queue-url https://sqs.us-east-2.amazonaws.com/789223369152/contacts-email-dlq

# 3. Identidades SES
aws sesv2 delete-email-identity --email-identity mauricio.andrade46@gmail.com
aws sesv2 delete-email-identity --email-identity mau.explorer@gmail.com

# 4. IAM
aws iam delete-role-policy --role-name contacts-api-task-role --policy-name contacts-publish-email-queue
aws iam delete-role --role-name contacts-api-task-role
aws iam delete-role-policy --role-name contacts-email-worker-task-role --policy-name contacts-consume-email-queue-send-ses
aws iam delete-role --role-name contacts-email-worker-task-role

# 5. Logs
aws logs delete-log-group --log-group-name /ecs/contacts-email-worker
```

Estes passos também estão em [`infra/aws-teardown.sh`](../infra/aws-teardown.sh).
