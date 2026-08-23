import 'api_client.dart';

/// Recuperacao de senha contra `/api/v1/auth`.
///
/// Os dois endpoints exigem apenas a API Key: o usuario perdeu o acesso a
/// conta, entao nao ha JWT para enviar (`requiresAuth: false`).
class PasswordResetService {
  PasswordResetService({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;

  /// `POST /auth/forgot-password`.
  ///
  /// A API responde a mesma coisa para e-mail cadastrado e nao cadastrado, de
  /// proposito - nem este metodo nem a interface conseguem distinguir os dois
  /// casos, e e assim que deve ser.
  Future<void> requestCode({required String email}) async {
    try {
      await _api.post<Map<String, dynamic>>(
        '/auth/forgot-password',
        data: {'email': email.trim()},
        requiresAuth: false,
      );
    } catch (error) {
      throw asApiException(error);
    }
  }

  /// `POST /auth/reset-password`.
  Future<void> confirmReset({
    required String email,
    required String code,
    required String newPassword,
  }) async {
    try {
      await _api.post<Map<String, dynamic>>(
        '/auth/reset-password',
        data: {
          'email': email.trim(),
          'code': code.trim(),
          'new_password': newPassword,
        },
        requiresAuth: false,
      );
    } catch (error) {
      throw asApiException(error);
    }
  }
}
