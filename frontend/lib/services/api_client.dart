import 'package:dio/dio.dart';

import '../config/app_config.dart';
import '../core/api_exception.dart';
import 'token_storage.dart';

/// Cliente HTTP unico da aplicacao.
///
/// Centraliza tudo o que seria repetido em cada tela:
///   * `X-API-Key`, `Authorization: Bearer <JWT>` e `Content-Type`;
///   * traducao de `DioException` para [ApiException] com mensagem amigavel;
///   * tratamento global de `401` (limpa o token e avisa o app, que redireciona
///     para o login) - nenhuma tela precisa implementar isso.
class ApiClient {
  ApiClient({required TokenStorage tokenStorage, Dio? dio})
    : _tokenStorage = tokenStorage,
      _dio =
          dio ??
          Dio(
            BaseOptions(
              baseUrl: ApiConfig.apiBaseUrl,
              connectTimeout: ApiConfig.connectTimeout,
              receiveTimeout: ApiConfig.receiveTimeout,
              contentType: Headers.jsonContentType,
              responseType: ResponseType.json,
              // Deixamos o interceptor decidir o que fazer com cada status.
              validateStatus: (status) => status != null && status < 400,
            ),
          ) {
    _dio.interceptors.add(
      InterceptorsWrapper(onRequest: _onRequest, onError: _onError),
    );
  }

  final Dio _dio;
  final TokenStorage _tokenStorage;

  /// Chamado quando a API devolve 401 em uma rota autenticada.
  void Function()? onUnauthorized;

  Dio get dio => _dio;

  Future<void> _onRequest(
    RequestOptions options,
    RequestInterceptorHandler handler,
  ) async {
    options.headers['X-API-Key'] = ApiConfig.apiKey;

    // O login nao possui token ainda; as demais rotas exigem o Bearer.
    if (options.extra['requiresAuth'] != false) {
      final token = await _tokenStorage.readToken();
      if (token != null && token.isNotEmpty) {
        options.headers['Authorization'] = 'Bearer $token';
      }
    }

    handler.next(options);
  }

  Future<void> _onError(
    DioException error,
    ErrorInterceptorHandler handler,
  ) async {
    final status = error.response?.statusCode;
    final requiresAuth = error.requestOptions.extra['requiresAuth'] != false;

    // 401 em rota autenticada => sessao invalida/expirada.
    if (status == 401 && requiresAuth) {
      await _tokenStorage.clear();
      onUnauthorized?.call();
    }

    handler.reject(
      DioException(
        requestOptions: error.requestOptions,
        response: error.response,
        type: error.type,
        error: _toApiException(error),
      ),
    );
  }

  ApiException _toApiException(DioException error) {
    final response = error.response;
    final status = response?.statusCode;

    if (status != null) {
      final data = response?.data;
      String? detail;
      String? code;

      if (data is Map) {
        code = data['code'] as String?;
        final rawDetail = data['detail'];
        if (rawDetail is String) {
          detail = rawDetail;
        } else if (rawDetail is List && rawDetail.isNotEmpty) {
          detail = rawDetail.first.toString();
        }
        // Erros de validacao (422) trazem a lista detalhada em `errors`.
        final errors = data['errors'];
        if (errors is List && errors.isNotEmpty) {
          final first = errors.first;
          if (first is Map) {
            final field = first['field'];
            final message = first['message'];
            detail = field == null || (field as String).isEmpty
                ? '$message'
                : '$field: $message';
          }
        }
      }

      return ApiException(
        detail ?? _messageForStatus(status),
        statusCode: status,
        code: code,
      );
    }

    return ApiException(_messageForConnection(error));
  }

  String _messageForStatus(int status) => switch (status) {
    400 => 'Requisicao invalida.',
    401 => 'Sessao expirada. Faca login novamente.',
    403 => 'Voce nao tem permissao para esta operacao.',
    404 => 'Registro nao encontrado.',
    409 => 'Registro ja existente.',
    422 => 'Verifique os dados informados.',
    >= 500 => 'O servidor encontrou um erro. Tente novamente.',
    _ => 'Nao foi possivel completar a operacao.',
  };

  String _messageForConnection(DioException error) => switch (error.type) {
    DioExceptionType.connectionTimeout ||
    DioExceptionType.sendTimeout ||
    DioExceptionType.receiveTimeout =>
      'Tempo de conexao esgotado. Verifique sua rede.',
    DioExceptionType.cancel => 'Requisicao cancelada.',
    _ =>
      'Nao foi possivel conectar em ${ApiConfig.baseUrl}. '
          'Confirme se a API esta no ar.',
  };

  // --- Verbos HTTP ---------------------------------------------------------

  Future<Response<T>> get<T>(
    String path, {
    Map<String, dynamic>? queryParameters,
    CancelToken? cancelToken,
  }) => _dio.get<T>(
    path,
    queryParameters: queryParameters,
    cancelToken: cancelToken,
  );

  Future<Response<T>> post<T>(
    String path, {
    Object? data,
    bool requiresAuth = true,
  }) => _dio.post<T>(
    path,
    data: data,
    options: Options(extra: {'requiresAuth': requiresAuth}),
  );

  Future<Response<T>> put<T>(String path, {Object? data}) =>
      _dio.put<T>(path, data: data);

  Future<Response<T>> delete<T>(String path) => _dio.delete<T>(path);
}

/// Converte qualquer falha do Dio na [ApiException] ja preparada pelo cliente.
ApiException asApiException(Object error) {
  if (error is ApiException) return error;
  if (error is DioException && error.error is ApiException) {
    return error.error as ApiException;
  }
  return ApiException('Erro inesperado: $error');
}
