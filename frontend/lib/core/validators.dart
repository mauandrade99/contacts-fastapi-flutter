/// Validacoes de formulario compartilhadas pelas telas.
class Validators {
  const Validators._();

  /// Formato basico de e-mail (a validacao definitiva e do backend).
  static final RegExp _emailPattern = RegExp(
    r'^[\w.!#$%&*+/=?^`{|}~-]+@[\w-]+(\.[\w-]+)+$',
  );

  static String? required(String? value, {String message = 'Campo obrigatorio.'}) {
    if (value == null || value.trim().isEmpty) return message;
    return null;
  }

  static String? email(String? value, {bool isRequired = false}) {
    final trimmed = value?.trim() ?? '';
    if (trimmed.isEmpty) {
      return isRequired ? 'Informe o e-mail.' : null;
    }
    if (!_emailPattern.hasMatch(trimmed)) return 'E-mail invalido.';
    return null;
  }

  static String? password(String? value) {
    if (value == null || value.isEmpty) return 'Informe a senha.';
    return null;
  }

  /// Politica minima de senha, identica a do backend (`UserCreate` e
  /// `ResetPasswordRequest`): 8 a 72 caracteres. Nao existe uma segunda
  /// politica no projeto.
  static const int minPasswordLength = 8;
  static const int maxPasswordLength = 72;

  static String? newPassword(String? value) {
    final password = value ?? '';
    if (password.isEmpty) return 'Informe a nova senha.';
    if (password.length < minPasswordLength) {
      return 'A senha deve ter ao menos $minPasswordLength caracteres.';
    }
    if (password.length > maxPasswordLength) {
      return 'A senha deve ter no maximo $maxPasswordLength caracteres.';
    }
    return null;
  }

  static String? confirmPassword(String? value, String password) {
    if (value == null || value.isEmpty) return 'Confirme a nova senha.';
    if (value != password) return 'As senhas nao conferem.';
    return null;
  }

  /// Codigo numerico recebido por e-mail.
  static String? resetCode(String? value, {int length = 6}) {
    final code = value?.trim() ?? '';
    if (code.isEmpty) return 'Informe o codigo recebido por e-mail.';
    if (code.length != length) return 'O codigo tem $length digitos.';
    if (int.tryParse(code) == null) return 'O codigo contem apenas numeros.';
    return null;
  }

  static String? maxLength(String? value, int max) {
    if (value != null && value.trim().length > max) {
      return 'Maximo de $max caracteres.';
    }
    return null;
  }
}
