import 'package:flutter/foundation.dart';

import '../core/api_exception.dart';
import '../services/password_reset_service.dart';

/// Etapa do fluxo de recuperacao.
enum PasswordResetStep {
  /// Informar o e-mail e solicitar o codigo.
  requestCode,

  /// Informar o codigo recebido e a nova senha.
  confirmReset,

  /// Senha alterada: a tela volta para o login.
  completed,
}

/// Estado das duas telas de "Esqueci minha senha".
///
/// Um unico controller cobre as duas etapas porque elas compartilham o e-mail
/// e formam um fluxo linear - separar em dois exigiria passar o e-mail entre
/// telas na mao.
class PasswordResetController extends ChangeNotifier {
  PasswordResetController({required PasswordResetService service})
    : _service = service;

  final PasswordResetService _service;

  PasswordResetStep _step = PasswordResetStep.requestCode;
  String _email = '';
  bool _isSubmitting = false;
  String? _errorMessage;

  PasswordResetStep get step => _step;
  String get email => _email;
  bool get isSubmitting => _isSubmitting;
  String? get errorMessage => _errorMessage;

  /// Solicita o codigo. Retorna `true` quando a API aceitou a solicitacao.
  ///
  /// "Aceitou" nao significa "o e-mail existe": a resposta e deliberadamente
  /// a mesma nos dois casos, e o envio e assincrono (SQS -> worker -> SES).
  Future<bool> requestCode(String email) async {
    _isSubmitting = true;
    _errorMessage = null;
    notifyListeners();

    try {
      await _service.requestCode(email: email);
      _email = email.trim();
      _step = PasswordResetStep.confirmReset;
      return true;
    } on ApiException catch (error) {
      _errorMessage = error.isRateLimited
          ? 'Muitas solicitacoes em pouco tempo. Aguarde alguns minutos.'
          : error.message;
      return false;
    } finally {
      _isSubmitting = false;
      notifyListeners();
    }
  }

  /// Confirma o codigo e grava a nova senha.
  Future<bool> confirmReset({
    required String code,
    required String newPassword,
  }) async {
    _isSubmitting = true;
    _errorMessage = null;
    notifyListeners();

    try {
      await _service.confirmReset(
        email: _email,
        code: code,
        newPassword: newPassword,
      );
      _step = PasswordResetStep.completed;
      return true;
    } on ApiException catch (error) {
      _errorMessage = error.isInvalidResetCode
          ? 'Codigo invalido ou expirado. Solicite um novo codigo.'
          : error.message;
      return false;
    } finally {
      _isSubmitting = false;
      notifyListeners();
    }
  }

  /// Volta para a etapa do e-mail (usuario quer corrigi-lo ou pedir outro codigo).
  void backToEmailStep() {
    _step = PasswordResetStep.requestCode;
    _errorMessage = null;
    notifyListeners();
  }

  /// Zera o fluxo ao entrar/sair da tela.
  void reset() {
    _step = PasswordResetStep.requestCode;
    _email = '';
    _isSubmitting = false;
    _errorMessage = null;
    notifyListeners();
  }

  void clearError() {
    if (_errorMessage == null) return;
    _errorMessage = null;
    notifyListeners();
  }
}
