import 'package:flutter/foundation.dart';

import '../core/api_exception.dart';
import '../models/user.dart';
import '../services/auth_service.dart';

enum AuthStatus {
  /// Ainda verificando se existe uma sessao salva.
  checking,
  authenticated,
  unauthenticated,
}

/// Estado de autenticacao da aplicacao.
///
/// E a unica fonte de verdade sobre "estou logado?". O widget raiz observa
/// este controller, portanto o redirecionamento para o login acontece em um
/// unico lugar - inclusive quando a API devolve 401 em qualquer requisicao.
class AuthController extends ChangeNotifier {
  AuthController({required AuthService authService}) : _authService = authService;

  final AuthService _authService;

  AuthStatus _status = AuthStatus.checking;
  User? _user;
  bool _isSubmitting = false;
  String? _errorMessage;
  bool _sessionExpired = false;

  AuthStatus get status => _status;
  User? get user => _user;
  bool get isSubmitting => _isSubmitting;
  String? get errorMessage => _errorMessage;

  /// Sinaliza (uma unica vez) que a sessao caiu por 401.
  bool get sessionExpired => _sessionExpired;

  /// Le a sessao persistida no armazenamento seguro na abertura do app.
  Future<void> bootstrap() async {
    final session = await _authService.restoreSession();
    _user = session?.user;
    _status = session == null ? AuthStatus.unauthenticated : AuthStatus.authenticated;
    notifyListeners();
  }

  Future<bool> login({required String email, required String password}) async {
    _isSubmitting = true;
    _errorMessage = null;
    _sessionExpired = false;
    notifyListeners();

    try {
      final session = await _authService.login(email: email, password: password);
      _user = session.user;
      _status = AuthStatus.authenticated;
      return true;
    } on ApiException catch (error) {
      _errorMessage = error.isInvalidCredentials
          ? 'E-mail ou senha invalidos.'
          : error.message;
      _status = AuthStatus.unauthenticated;
      return false;
    } finally {
      _isSubmitting = false;
      notifyListeners();
    }
  }

  Future<void> logout() async {
    await _authService.logout();
    _user = null;
    _errorMessage = null;
    _sessionExpired = false;
    _status = AuthStatus.unauthenticated;
    notifyListeners();
  }

  /// Chamado pelo [ApiClient] quando a API responde 401 (token expirado).
  void handleSessionExpired() {
    if (_status == AuthStatus.unauthenticated) return;
    _user = null;
    _sessionExpired = true;
    _errorMessage = 'Sua sessao expirou. Faca login novamente.';
    _status = AuthStatus.unauthenticated;
    notifyListeners();
  }

  /// Consome o aviso de sessao expirada apos exibi-lo.
  void acknowledgeSessionExpired() {
    _sessionExpired = false;
  }

  void clearError() {
    if (_errorMessage == null) return;
    _errorMessage = null;
    notifyListeners();
  }
}
