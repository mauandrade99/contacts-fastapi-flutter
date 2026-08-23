import '../models/user.dart';
import 'api_client.dart';
import 'token_storage.dart';

/// Resultado do login: token + usuario autenticado.
class AuthSession {
  const AuthSession({required this.token, required this.user});

  final String token;
  final User user;
}

/// Operacoes de autenticacao contra `/api/v1/auth`.
class AuthService {
  AuthService({required ApiClient apiClient, required TokenStorage tokenStorage})
    : _api = apiClient,
      _storage = tokenStorage;

  final ApiClient _api;
  final TokenStorage _storage;

  /// `POST /auth/login` - exige apenas a API Key (o JWT ainda nao existe).
  Future<AuthSession> login({
    required String email,
    required String password,
  }) async {
    try {
      final response = await _api.post<Map<String, dynamic>>(
        '/auth/login',
        data: {'email': email.trim(), 'password': password},
        requiresAuth: false,
      );

      final body = response.data ?? const {};
      final session = AuthSession(
        token: body['access_token'] as String,
        user: User.fromJson(Map<String, dynamic>.from(body['user'] as Map)),
      );

      await _storage.saveSession(token: session.token, user: session.user);
      return session;
    } catch (error) {
      throw asApiException(error);
    }
  }

  /// Recupera a sessao persistida (usada na inicializacao do app).
  Future<AuthSession?> restoreSession() async {
    final token = await _storage.readToken();
    final user = await _storage.readUser();
    if (token == null || token.isEmpty || user == null) return null;
    return AuthSession(token: token, user: user);
  }

  /// Logout: remove o token do armazenamento seguro.
  Future<void> logout() => _storage.clear();
}
