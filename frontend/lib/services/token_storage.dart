import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

import '../models/user.dart';

/// Armazenamento seguro do JWT e dos dados do usuario autenticado.
///
/// Usa `flutter_secure_storage` (Keychain no iOS/macOS, EncryptedSharedPrefs
/// no Android, DPAPI no Windows, WebCrypto no navegador). O token nunca vai
/// para SharedPreferences/localStorage em texto puro.
class TokenStorage {
  TokenStorage({FlutterSecureStorage? storage})
    : _storage =
          storage ??
          const FlutterSecureStorage(
            // Android: AES-GCM sobre EncryptedSharedPreferences (padrao da v11).
            aOptions: AndroidOptions(),
            // iOS/macOS: item do Keychain acessivel apos o primeiro desbloqueio.
            iOptions: IOSOptions(
              accessibility: KeychainAccessibility.first_unlock,
            ),
          );

  static const String _tokenKey = 'auth.access_token';
  static const String _userKey = 'auth.user';

  final FlutterSecureStorage _storage;

  /// Cache em memoria: evita I/O a cada requisicao no interceptor do Dio.
  String? _cachedToken;

  Future<void> saveSession({required String token, required User user}) async {
    _cachedToken = token;
    await _storage.write(key: _tokenKey, value: token);
    await _storage.write(key: _userKey, value: jsonEncode(user.toJson()));
  }

  Future<String?> readToken() async {
    _cachedToken ??= await _storage.read(key: _tokenKey);
    return _cachedToken;
  }

  /// Versao sincrona usada pelo interceptor apos o primeiro carregamento.
  String? get cachedToken => _cachedToken;

  Future<User?> readUser() async {
    final raw = await _storage.read(key: _userKey);
    if (raw == null || raw.isEmpty) return null;
    try {
      return User.fromJson(jsonDecode(raw) as Map<String, dynamic>);
    } on FormatException {
      // Dado corrompido: descarta a sessao em vez de quebrar a inicializacao.
      await clear();
      return null;
    }
  }

  /// Logout: remove token e usuario do armazenamento seguro.
  Future<void> clear() async {
    _cachedToken = null;
    await _storage.delete(key: _tokenKey);
    await _storage.delete(key: _userKey);
  }
}
