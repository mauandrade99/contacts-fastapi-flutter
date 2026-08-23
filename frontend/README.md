# contacts_app — frontend Flutter

Aplicativo Flutter da agenda de contatos. Consome a API FastAPI do diretório
[`../backend`](../backend) enviando `X-API-Key` e `Authorization: Bearer <JWT>`.

A documentação completa (arquitetura, configuração, Docker, testes) está no
[README da raiz do projeto](../README.md).

## Uso rápido

```bash
flutter pub get

# com a API em http://localhost:8000 nao e preciso configurar nada
flutter run -d chrome

# apontando para outro ambiente
flutter run \
  --dart-define=API_BASE_URL=https://api.meudominio.com \
  --dart-define=API_KEY=chave-do-ambiente
```

## Testes

```bash
flutter analyze
flutter test

# integracao real (exige `docker compose up` na raiz)
flutter test test/api_integration_test.dart --dart-define=API_BASE_URL=http://localhost:8000
```

## Organização

```text
lib/
├── main.dart      # injecao de dependencias + AuthGate (login x contatos)
├── config/        # ApiConfig.baseUrl, API Key, page size
├── core/          # ApiException, Validators
├── models/        # User, Contact, PaginatedResult
├── services/      # ApiClient (Dio) · AuthService · ContactService · TokenStorage
├── state/         # AuthController · ContactsController (ChangeNotifier)
├── screens/       # login/ · contacts/
├── widgets/       # AppFeedback, confirmDialog, EmptyState, ContactTile
└── theme/         # AppTheme (Material 3, claro e escuro)
```
