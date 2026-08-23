import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../models/contact.dart';
import '../../state/auth_controller.dart';
import '../../state/contacts_controller.dart';
import '../../widgets/app_feedback.dart';
import '../../widgets/contact_tile.dart';
import 'contact_form_screen.dart';

/// Listagem de contatos com busca, paginacao e acoes de CRUD.
class ContactsScreen extends StatefulWidget {
  const ContactsScreen({super.key});

  @override
  State<ContactsScreen> createState() => _ContactsScreenState();
}

class _ContactsScreenState extends State<ContactsScreen> {
  final _scrollController = ScrollController();
  final _searchController = TextEditingController();

  @override
  void initState() {
    super.initState();
    _scrollController.addListener(_onScroll);
    WidgetsBinding.instance.addPostFrameCallback((_) {
      context.read<ContactsController>().load();
    });
  }

  @override
  void dispose() {
    _scrollController
      ..removeListener(_onScroll)
      ..dispose();
    _searchController.dispose();
    super.dispose();
  }

  void _onScroll() {
    if (!_scrollController.hasClients) return;
    final position = _scrollController.position;
    if (position.pixels >= position.maxScrollExtent - 240) {
      context.read<ContactsController>().loadMore();
    }
  }

  Future<void> _openForm({Contact? contact}) async {
    await Navigator.of(context).push<bool>(
      MaterialPageRoute(
        builder: (_) => ContactFormScreen(contact: contact),
      ),
    );
  }

  Future<void> _confirmDelete(Contact contact) async {
    final confirmed = await confirmDialog(
      context,
      title: 'Excluir contato',
      message: 'Tem certeza que deseja excluir este contato?\n\n${contact.name}',
      confirmLabel: 'Excluir',
      destructive: true,
    );
    if (!confirmed || !mounted) return;

    final error = await context.read<ContactsController>().delete(contact.id);
    if (!mounted) return;

    if (error != null) {
      AppFeedback.error(context, error);
    } else {
      AppFeedback.success(context, 'Contato excluido.');
    }
  }

  Future<void> _confirmLogout() async {
    final confirmed = await confirmDialog(
      context,
      title: 'Sair',
      message: 'Deseja encerrar a sessao?',
      confirmLabel: 'Sair',
    );
    if (!confirmed || !mounted) return;

    context.read<ContactsController>().reset();
    await context.read<AuthController>().logout();
  }

  @override
  Widget build(BuildContext context) {
    final theme = Theme.of(context);
    final controller = context.watch<ContactsController>();
    final user = context.select<AuthController, String?>(
      (auth) => auth.user?.name,
    );

    return Scaffold(
      appBar: AppBar(
        title: const Text('Contatos'),
        actions: [
          IconButton(
            tooltip: 'Atualizar lista',
            icon: const Icon(Icons.refresh),
            onPressed: controller.isLoading ? null : controller.load,
          ),
          PopupMenuButton<String>(
            tooltip: 'Conta',
            icon: const Icon(Icons.account_circle_outlined),
            onSelected: (value) {
              if (value == 'logout') _confirmLogout();
            },
            itemBuilder: (context) => [
              PopupMenuItem<String>(
                enabled: false,
                child: Text(
                  user ?? 'Usuario',
                  style: theme.textTheme.bodyMedium?.copyWith(
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              const PopupMenuDivider(),
              const PopupMenuItem<String>(
                value: 'logout',
                child: ListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  leading: Icon(Icons.logout),
                  title: Text('Sair'),
                ),
              ),
            ],
          ),
          const SizedBox(width: 4),
        ],
        bottom: PreferredSize(
          preferredSize: const Size.fromHeight(68),
          child: Padding(
            padding: const EdgeInsets.fromLTRB(12, 0, 12, 12),
            child: TextField(
              controller: _searchController,
              onChanged: controller.onSearchChanged,
              textInputAction: TextInputAction.search,
              decoration: InputDecoration(
                hintText: 'Buscar por nome, e-mail, empresa ou telefone',
                prefixIcon: const Icon(Icons.search),
                suffixIcon: controller.isSearching
                    ? IconButton(
                        tooltip: 'Limpar busca',
                        icon: const Icon(Icons.close),
                        onPressed: () {
                          _searchController.clear();
                          controller.clearSearch();
                        },
                      )
                    : null,
                filled: true,
                fillColor: theme.colorScheme.surface,
                contentPadding: const EdgeInsets.symmetric(vertical: 4),
                border: OutlineInputBorder(
                  borderRadius: BorderRadius.circular(28),
                  borderSide: BorderSide.none,
                ),
              ),
            ),
          ),
        ),
      ),
      floatingActionButton: FloatingActionButton.extended(
        onPressed: () => _openForm(),
        icon: const Icon(Icons.person_add_alt_1),
        label: const Text('Adicionar'),
      ),
      body: RefreshIndicator(
        onRefresh: controller.load,
        child: _buildBody(controller),
      ),
    );
  }

  Widget _buildBody(ContactsController controller) {
    if (controller.isLoading && controller.contacts.isEmpty) {
      return const Center(child: CircularProgressIndicator());
    }

    if (controller.errorMessage != null && controller.contacts.isEmpty) {
      return _scrollable(
        EmptyState(
          icon: Icons.cloud_off,
          title: 'Nao foi possivel carregar os contatos',
          message: controller.errorMessage,
          actionLabel: 'Tentar novamente',
          onAction: controller.load,
        ),
      );
    }

    if (controller.contacts.isEmpty) {
      return _scrollable(
        controller.isSearching
            ? const EmptyState(
                icon: Icons.search_off,
                title: 'Nenhum contato encontrado',
                message: 'Tente outro termo de busca.',
              )
            : const EmptyState(
                icon: Icons.contacts_outlined,
                title: 'Nenhum contato cadastrado',
                message: 'Toque em "Adicionar" para criar o primeiro contato.',
              ),
      );
    }

    final itemCount = controller.contacts.length + 2;

    return ListView.builder(
      controller: _scrollController,
      physics: const AlwaysScrollableScrollPhysics(),
      padding: const EdgeInsets.only(top: 8, bottom: 96),
      itemCount: itemCount,
      itemBuilder: (context, index) {
        if (index == 0) return _resultSummary(controller);

        if (index == itemCount - 1) {
          if (controller.isLoadingMore) {
            return const Padding(
              padding: EdgeInsets.symmetric(vertical: 20),
              child: Center(child: CircularProgressIndicator()),
            );
          }
          return const SizedBox(height: 8);
        }

        final contact = controller.contacts[index - 1];
        return ContactTile(
          contact: contact,
          onEdit: () => _openForm(contact: contact),
          onDelete: () => _confirmDelete(contact),
        );
      },
    );
  }

  Widget _resultSummary(ContactsController controller) {
    final theme = Theme.of(context);
    final shown = controller.contacts.length;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 4, 20, 8),
      child: Text(
        controller.total == shown
            ? '$shown contato(s)'
            : 'Exibindo $shown de ${controller.total} contato(s)',
        style: theme.textTheme.bodySmall?.copyWith(
          color: theme.colorScheme.onSurfaceVariant,
        ),
      ),
    );
  }

  /// Mantem o pull-to-refresh funcional mesmo quando a lista esta vazia.
  Widget _scrollable(Widget child) => LayoutBuilder(
    builder: (context, constraints) => SingleChildScrollView(
      physics: const AlwaysScrollableScrollPhysics(),
      child: ConstrainedBox(
        constraints: BoxConstraints(minHeight: constraints.maxHeight),
        child: child,
      ),
    ),
  );
}
