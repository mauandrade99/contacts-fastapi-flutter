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

  static String? maxLength(String? value, int max) {
    if (value != null && value.trim().length > max) {
      return 'Maximo de $max caracteres.';
    }
    return null;
  }
}
