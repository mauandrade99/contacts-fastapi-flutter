import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import 'config/app_config.dart';
import 'screens/contacts/contacts_screen.dart';
import 'screens/login/login_screen.dart';
import 'services/api_client.dart';
import 'services/auth_service.dart';
import 'services/contact_service.dart';
import 'services/password_reset_service.dart';
import 'services/token_storage.dart';
import 'state/auth_controller.dart';
import 'state/contacts_controller.dart';
import 'state/password_reset_controller.dart';
import 'theme/app_theme.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();

  // --- Composicao das dependencias (feita uma unica vez) -------------------
  final tokenStorage = TokenStorage();
  final apiClient = ApiClient(tokenStorage: tokenStorage);

  final authController = AuthController(
    authService: AuthService(apiClient: apiClient, tokenStorage: tokenStorage),
  );
  final contactsController = ContactsController(
    contactService: ContactService(apiClient: apiClient),
  );
  final passwordResetController = PasswordResetController(
    service: PasswordResetService(apiClient: apiClient),
  );

  // Tratamento global de 401: qualquer requisicao que receba 401 derruba a
  // sessao e o AuthGate redireciona para o login. As telas nao sabem disso.
  apiClient.onUnauthorized = () {
    contactsController.reset();
    authController.handleSessionExpired();
  };

  // Restaura a sessao salva no armazenamento seguro.
  authController.bootstrap();

  runApp(
    ContactsApp(
      authController: authController,
      contactsController: contactsController,
      passwordResetController: passwordResetController,
    ),
  );
}

class ContactsApp extends StatelessWidget {
  const ContactsApp({
    super.key,
    required this.authController,
    required this.contactsController,
    required this.passwordResetController,
  });

  final AuthController authController;
  final ContactsController contactsController;
  final PasswordResetController passwordResetController;

  @override
  Widget build(BuildContext context) {
    return MultiProvider(
      providers: [
        ChangeNotifierProvider<AuthController>.value(value: authController),
        ChangeNotifierProvider<ContactsController>.value(
          value: contactsController,
        ),
        ChangeNotifierProvider<PasswordResetController>.value(
          value: passwordResetController,
        ),
      ],
      child: MaterialApp(
        title: AppInfo.appName,
        debugShowCheckedModeBanner: false,
        theme: AppTheme.light,
        darkTheme: AppTheme.dark,
        home: const AuthGate(),
      ),
    );
  }
}

/// Decide, em um unico ponto, se o usuario ve o login ou a lista de contatos.
class AuthGate extends StatelessWidget {
  const AuthGate({super.key});

  @override
  Widget build(BuildContext context) {
    final status = context.select<AuthController, AuthStatus>(
      (auth) => auth.status,
    );

    return switch (status) {
      AuthStatus.checking => const _SplashScreen(),
      AuthStatus.authenticated => const ContactsScreen(),
      AuthStatus.unauthenticated => const LoginScreen(),
    };
  }
}

class _SplashScreen extends StatelessWidget {
  const _SplashScreen();

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    return Scaffold(
      body: Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              Icons.contacts_rounded,
              size: 56,
              color: theme.colorScheme.primary,
            ),
            const SizedBox(height: 24),
            const SizedBox(
              height: 28,
              width: 28,
              child: CircularProgressIndicator(strokeWidth: 3),
            ),
          ],
        ),
      ),
    );
  }
}
