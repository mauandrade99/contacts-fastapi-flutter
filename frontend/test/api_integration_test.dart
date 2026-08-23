@Tags(['integration'])
library;

import 'package:contacts_app/config/app_config.dart';
import 'package:contacts_app/core/api_exception.dart';
import 'package:contacts_app/models/contact.dart';
import 'package:contacts_app/models/user.dart';
import 'package:contacts_app/services/api_client.dart';
import 'package:contacts_app/services/auth_service.dart';
import 'package:contacts_app/services/contact_service.dart';
import 'package:contacts_app/services/token_storage.dart';
import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';

/// Teste de integracao real contra o backend em `http://localhost:8000`.
///
/// Executa somente quando a API esta no ar (`docker compose up`):
///
///     flutter test test/api_integration_test.dart
///
/// Sem a API disponivel, os testes sao marcados como "skip" em vez de falhar,
/// para nao quebrar a suite padrao (`flutter test`).

/// Substitui o armazenamento seguro por memoria: o plugin nativo nao esta
/// disponivel em `flutter test`, mas o resto do fluxo e o codigo de producao.
class InMemoryTokenStorage extends TokenStorage {
  String? _token;
  User? _user;

  @override
  Future<void> saveSession({required String token, required User user}) async {
    _token = token;
    _user = user;
  }

  @override
  Future<String?> readToken() async => _token;

  @override
  String? get cachedToken => _token;

  @override
  Future<User?> readUser() async => _user;

  @override
  Future<void> clear() async {
    _token = null;
    _user = null;
  }
}

Future<bool> _apiIsUp() async {
  try {
    final response = await Dio()
        .get<Map<String, dynamic>>('${ApiConfig.baseUrl}/health')
        .timeout(const Duration(seconds: 3));
    return response.data?['status'] == 'ok';
  } catch (_) {
    return false;
  }
}

void main() {
  // Credenciais parametrizaveis, para o mesmo teste servir ao ambiente local
  // e ao backend na AWS:
  //   flutter test test/api_integration_test.dart   //     --dart-define=API_BASE_URL=http://<alb-dns>   //     --dart-define=API_KEY=<chave>   //     --dart-define=TEST_EMAIL=<email> --dart-define=TEST_PASSWORD=<senha>
  const email = String.fromEnvironment(
    'TEST_EMAIL',
    defaultValue: 'usuario@teste.com',
  );
  const password = String.fromEnvironment(
    'TEST_PASSWORD',
    defaultValue: 'SenhaForte123',
  );

  late bool apiUp;

  setUpAll(() async {
    apiUp = await _apiIsUp();
  });

  test('fluxo completo: login -> criar -> buscar -> editar -> excluir', () async {
    if (!apiUp) {
      markTestSkipped('API indisponivel em ${ApiConfig.baseUrl}');
      return;
    }

    final storage = InMemoryTokenStorage();
    final apiClient = ApiClient(tokenStorage: storage);
    var unauthorizedCalls = 0;
    apiClient.onUnauthorized = () => unauthorizedCalls++;

    final authService = AuthService(apiClient: apiClient, tokenStorage: storage);
    final contactService = ContactService(apiClient: apiClient);

    // --- login -------------------------------------------------------------
    final session = await authService.login(email: email, password: password);
    expect(session.token, isNotEmpty);
    expect(session.user.email, email);
    expect(await storage.readToken(), session.token);

    // --- criar -------------------------------------------------------------
    final created = await contactService.create(
      const Contact(
        id: 0,
        name: 'Contato Integracao Flutter',
        email: 'integracao@exemplo.com',
        phone: '11955554444',
        company: 'Flutter QA',
        notes: 'criado pelo teste de integracao',
      ),
    );
    expect(created.id, greaterThan(0));
    expect(created.name, 'Contato Integracao Flutter');

    // --- buscar ------------------------------------------------------------
    final found = await contactService.list(search: 'Integracao Flutter');
    expect(found.items.map((c) => c.id), contains(created.id));

    // --- editar ------------------------------------------------------------
    final updated = await contactService.update(
      created.copyWith(name: 'Contato Integracao Editado', company: 'Flutter QA 2'),
    );
    expect(updated.name, 'Contato Integracao Editado');
    expect((await contactService.getById(created.id)).company, 'Flutter QA 2');

    // --- excluir -----------------------------------------------------------
    await contactService.delete(created.id);
    await expectLater(
      contactService.getById(created.id),
      throwsA(
        isA<ApiException>().having((e) => e.statusCode, 'statusCode', 404),
      ),
    );

    expect(unauthorizedCalls, 0);
  });

  test('credenciais invalidas retornam 401 tratado', () async {
    if (!apiUp) {
      markTestSkipped('API indisponivel em ${ApiConfig.baseUrl}');
      return;
    }

    final storage = InMemoryTokenStorage();
    final authService = AuthService(
      apiClient: ApiClient(tokenStorage: storage),
      tokenStorage: storage,
    );

    await expectLater(
      authService.login(email: email, password: 'senha-errada'),
      throwsA(
        isA<ApiException>()
            .having((e) => e.statusCode, 'statusCode', 401)
            .having((e) => e.isInvalidCredentials, 'isInvalidCredentials', true),
      ),
    );
    expect(await storage.readToken(), isNull);
  });

  test('401 em rota autenticada dispara o tratamento global', () async {
    if (!apiUp) {
      markTestSkipped('API indisponivel em ${ApiConfig.baseUrl}');
      return;
    }

    final storage = InMemoryTokenStorage();
    await storage.saveSession(
      token: 'token.invalido.aqui',
      user: const User(id: 1, name: 'X', email: email),
    );

    final apiClient = ApiClient(tokenStorage: storage);
    var unauthorizedCalls = 0;
    apiClient.onUnauthorized = () => unauthorizedCalls++;

    await expectLater(
      ContactService(apiClient: apiClient).list(),
      throwsA(isA<ApiException>().having((e) => e.isUnauthorized, 'isUnauthorized', true)),
    );

    // O ApiClient limpou o token e avisou o app (que redireciona ao login).
    expect(unauthorizedCalls, 1);
    expect(await storage.readToken(), isNull);
  });
}
