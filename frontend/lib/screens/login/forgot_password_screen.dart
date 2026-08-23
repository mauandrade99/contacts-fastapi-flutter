import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:provider/provider.dart';

import '../../core/validators.dart';
import '../../state/password_reset_controller.dart';
import '../../widgets/app_feedback.dart';

/// Fluxo "Esqueci minha senha", em duas etapas na mesma tela:
///
///   1. informar o e-mail e solicitar o codigo;
///   2. informar o codigo recebido e a nova senha.
///
/// Manter as duas etapas aqui evita passar o e-mail entre rotas e deixa o
/// botao "usar outro e-mail" trivial.
class ForgotPasswordScreen extends StatefulWidget {
  const ForgotPasswordScreen({super.key});

  @override
  State<ForgotPasswordScreen> createState() => _ForgotPasswordScreenState();
}

class _ForgotPasswordScreenState extends State<ForgotPasswordScreen> {
  final _emailFormKey = GlobalKey<FormState>();
  final _resetFormKey = GlobalKey<FormState>();

  final _emailController = TextEditingController();
  final _codeController = TextEditingController();
  final _passwordController = TextEditingController();
  final _confirmController = TextEditingController();

  final _passwordFocus = FocusNode();
  final _confirmFocus = FocusNode();

  bool _obscurePassword = true;

  @override
  void dispose() {
    _emailController.dispose();
    _codeController.dispose();
    _passwordController.dispose();
    _confirmController.dispose();
    _passwordFocus.dispose();
    _confirmFocus.dispose();
    super.dispose();
  }

  PasswordResetController get _controller =>
      context.read<PasswordResetController>();

  Future<void> _submitEmail() async {
    FocusScope.of(context).unfocus();
    if (!(_emailFormKey.currentState?.validate() ?? false)) return;

    final controller = _controller;
    final accepted = await controller.requestCode(_emailController.text);

    if (!mounted) return;
    if (accepted) {
      // Mensagem deliberadamente neutra: a interface nao sabe - e nao pode
      // revelar - se o e-mail esta cadastrado (item 28).
      AppFeedback.info(
        context,
        'Se este e-mail estiver cadastrado, voce recebera as instrucoes de recuperacao.',
      );
    } else {
      AppFeedback.error(
        context,
        controller.errorMessage ?? 'Nao foi possivel solicitar o codigo.',
      );
    }
  }

  Future<void> _submitReset() async {
    FocusScope.of(context).unfocus();
    if (!(_resetFormKey.currentState?.validate() ?? false)) return;

    final controller = _controller;
    final success = await controller.confirmReset(
      code: _codeController.text,
      newPassword: _passwordController.text,
    );

    if (!mounted) return;
    if (success) {
      AppFeedback.success(context, 'Senha alterada com sucesso.');
      Navigator.of(context).pop();
    } else {
      AppFeedback.error(
        context,
        controller.errorMessage ?? 'Nao foi possivel alterar a senha.',
      );
    }
  }

  void _backToEmail() {
    _codeController.clear();
    _passwordController.clear();
    _confirmController.clear();
    _controller.backToEmailStep();
  }

  @override
  Widget build(BuildContext context) {
    final step = context.select<PasswordResetController, PasswordResetStep>(
      (controller) => controller.step,
    );

    return Scaffold(
      appBar: AppBar(title: const Text('Recuperar senha')),
      body: SafeArea(
        child: Center(
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(24),
            child: ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 420),
              child: step == PasswordResetStep.requestCode
                  ? _buildEmailStep(context)
                  : _buildResetStep(context),
            ),
          ),
        ),
      ),
    );
  }

  // --- Etapa 1: e-mail -----------------------------------------------------

  Widget _buildEmailStep(BuildContext context) {
    final theme = Theme.of(context);
    final isSubmitting = context.select<PasswordResetController, bool>(
      (controller) => controller.isSubmitting,
    );

    return Form(
      key: _emailFormKey,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Icon(
            Icons.lock_reset_rounded,
            size: 56,
            color: theme.colorScheme.primary,
          ),
          const SizedBox(height: 16),
          Text(
            'Esqueci minha senha',
            textAlign: TextAlign.center,
            style: theme.textTheme.headlineSmall?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            'Informe o e-mail da sua conta. Enviaremos um codigo de '
            'recuperacao valido por alguns minutos.',
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 32),
          TextFormField(
            controller: _emailController,
            enabled: !isSubmitting,
            keyboardType: TextInputType.emailAddress,
            textInputAction: TextInputAction.done,
            autofillHints: const [AutofillHints.username],
            decoration: const InputDecoration(
              labelText: 'E-mail',
              prefixIcon: Icon(Icons.alternate_email),
            ),
            validator: (value) => Validators.email(value, isRequired: true),
            onFieldSubmitted: (_) => _submitEmail(),
          ),
          const SizedBox(height: 28),
          FilledButton(
            onPressed: isSubmitting ? null : _submitEmail,
            style: FilledButton.styleFrom(
              minimumSize: const Size.fromHeight(50),
            ),
            child: isSubmitting
                ? const _ButtonSpinner()
                : const Text('Solicitar codigo'),
          ),
          const SizedBox(height: 8),
          TextButton(
            onPressed: isSubmitting ? null : () => Navigator.of(context).pop(),
            child: const Text('Voltar para o login'),
          ),
        ],
      ),
    );
  }

  // --- Etapa 2: codigo + nova senha ---------------------------------------

  Widget _buildResetStep(BuildContext context) {
    final theme = Theme.of(context);
    final controller = context.watch<PasswordResetController>();
    final isSubmitting = controller.isSubmitting;

    return Form(
      key: _resetFormKey,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Icon(
            Icons.mark_email_read_outlined,
            size: 56,
            color: theme.colorScheme.primary,
          ),
          const SizedBox(height: 16),
          Text(
            'Informe o codigo enviado ao seu e-mail',
            textAlign: TextAlign.center,
            style: theme.textTheme.titleLarge?.copyWith(
              fontWeight: FontWeight.w600,
            ),
          ),
          const SizedBox(height: 8),
          Text(
            controller.email,
            textAlign: TextAlign.center,
            style: theme.textTheme.bodyMedium?.copyWith(
              color: theme.colorScheme.onSurfaceVariant,
            ),
          ),
          const SizedBox(height: 32),
          TextFormField(
            controller: _codeController,
            enabled: !isSubmitting,
            keyboardType: TextInputType.number,
            textInputAction: TextInputAction.next,
            maxLength: 6,
            autofocus: true,
            inputFormatters: [FilteringTextInputFormatter.digitsOnly],
            style: const TextStyle(fontSize: 22, letterSpacing: 8),
            textAlign: TextAlign.center,
            decoration: const InputDecoration(
              labelText: 'Codigo',
              counterText: '',
              prefixIcon: Icon(Icons.pin_outlined),
            ),
            validator: Validators.resetCode,
            onFieldSubmitted: (_) => _passwordFocus.requestFocus(),
          ),
          const SizedBox(height: 16),
          TextFormField(
            controller: _passwordController,
            focusNode: _passwordFocus,
            enabled: !isSubmitting,
            obscureText: _obscurePassword,
            textInputAction: TextInputAction.next,
            autofillHints: const [AutofillHints.newPassword],
            decoration: InputDecoration(
              labelText: 'Nova senha',
              helperText:
                  'Minimo de ${Validators.minPasswordLength} caracteres.',
              prefixIcon: const Icon(Icons.lock_outline),
              suffixIcon: IconButton(
                tooltip: _obscurePassword ? 'Mostrar' : 'Ocultar',
                icon: Icon(
                  _obscurePassword
                      ? Icons.visibility_outlined
                      : Icons.visibility_off_outlined,
                ),
                onPressed: () =>
                    setState(() => _obscurePassword = !_obscurePassword),
              ),
            ),
            validator: Validators.newPassword,
            onFieldSubmitted: (_) => _confirmFocus.requestFocus(),
          ),
          const SizedBox(height: 16),
          TextFormField(
            controller: _confirmController,
            focusNode: _confirmFocus,
            enabled: !isSubmitting,
            obscureText: _obscurePassword,
            textInputAction: TextInputAction.done,
            autofillHints: const [AutofillHints.newPassword],
            decoration: const InputDecoration(
              labelText: 'Confirmar nova senha',
              prefixIcon: Icon(Icons.lock_outline),
            ),
            validator: (value) =>
                Validators.confirmPassword(value, _passwordController.text),
            onFieldSubmitted: (_) => _submitReset(),
          ),
          const SizedBox(height: 28),
          FilledButton(
            onPressed: isSubmitting ? null : _submitReset,
            style: FilledButton.styleFrom(
              minimumSize: const Size.fromHeight(50),
            ),
            child: isSubmitting
                ? const _ButtonSpinner()
                : const Text('Alterar senha'),
          ),
          const SizedBox(height: 8),
          TextButton(
            onPressed: isSubmitting ? null : _backToEmail,
            child: const Text('Nao recebi o codigo / usar outro e-mail'),
          ),
        ],
      ),
    );
  }
}

class _ButtonSpinner extends StatelessWidget {
  const _ButtonSpinner();

  @override
  Widget build(BuildContext context) => const SizedBox(
    height: 22,
    width: 22,
    child: CircularProgressIndicator(strokeWidth: 2.5, color: Colors.white),
  );
}
