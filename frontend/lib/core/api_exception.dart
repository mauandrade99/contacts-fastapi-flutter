/// Erro de API ja traduzido para uma mensagem apresentavel ao usuario.
///
/// As telas nunca lidam com `DioException`: o [ApiClient] converte tudo para
/// esta excecao, com mensagem amigavel e o `code` devolvido pelo backend.
class ApiException implements Exception {
  const ApiException(this.message, {this.statusCode, this.code});

  final String message;
  final int? statusCode;
  final String? code;

  /// Falta/expiracao de credenciais (tratado globalmente pelo app).
  bool get isUnauthorized => statusCode == 401;

  /// Credenciais de login incorretas.
  bool get isInvalidCredentials =>
      code == 'invalid_credentials' || code == 'inactive_user';

  @override
  String toString() => 'ApiException($statusCode, $code): $message';
}
