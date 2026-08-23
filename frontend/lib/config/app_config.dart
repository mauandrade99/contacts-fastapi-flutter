import 'package:flutter/foundation.dart';

/// Configuracao de ambiente do aplicativo.
///
/// Nada de endereco de API espalhado pelo codigo: todo acesso passa por
/// [ApiConfig.baseUrl]. Os valores podem ser sobrescritos em tempo de build,
/// o que permite apontar para a AWS sem alterar uma linha de codigo:
///
///     flutter run --dart-define=API_BASE_URL=https://api.meudominio.com
///                 --dart-define=API_KEY=chave-do-ambiente
class ApiConfig {
  const ApiConfig._();

  /// Sobrescrita opcional via `--dart-define=API_BASE_URL=...`.
  static const String _baseUrlOverride = String.fromEnvironment('API_BASE_URL');

  /// API Key da aplicacao, enviada no header `X-API-Key`.
  ///
  /// ATENCAO: uma API Key embutida em um aplicativo Flutter/mobile NAO e um
  /// segredo forte - o binario pode ser inspecionado e a chave extraida. Aqui
  /// ela funciona como camada adicional de identificacao/controle do cliente
  /// da API. A autenticacao e a autorizacao reais dependem do JWT emitido pelo
  /// backend apos o login.
  /// O valor padrao corresponde ao `API_KEY` de `backend/.env.example`, para
  /// que o ambiente local funcione sem nenhuma configuracao extra.
  static const String apiKey = String.fromEnvironment(
    'API_KEY',
    defaultValue: 'chave-local-de-desenvolvimento',
  );

  /// Endereco base do backend, resolvido por plataforma quando nao ha override.
  static String get baseUrl {
    if (_baseUrlOverride.isNotEmpty) return _baseUrlOverride;
    return _defaultBaseUrl;
  }

  static String get _defaultBaseUrl {
    // Flutter Web roda no navegador do proprio host.
    if (kIsWeb) return 'http://localhost:8000';

    switch (defaultTargetPlatform) {
      // O emulador Android enxerga o host atraves de 10.0.2.2.
      case TargetPlatform.android:
        return 'http://10.0.2.2:8000';
      // Simulador iOS, Windows, macOS e Linux compartilham a rede do host.
      default:
        return 'http://localhost:8000';
    }
  }

  /// Prefixo versionado dos endpoints de negocio.
  static String get apiBaseUrl => '$baseUrl/api/v1';

  static const Duration connectTimeout = Duration(seconds: 15);
  static const Duration receiveTimeout = Duration(seconds: 20);

  /// Tamanho de pagina usado na listagem de contatos.
  static const int pageSize = 20;
}

/// Metadados exibidos na interface.
class AppInfo {
  const AppInfo._();

  static const String appName = 'Contatos';
}
