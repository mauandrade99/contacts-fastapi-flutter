import 'dart:async';

import 'package:flutter/foundation.dart';

import '../config/app_config.dart';
import '../core/api_exception.dart';
import '../models/contact.dart';
import '../services/contact_service.dart';

/// Estado da listagem de contatos: busca, paginacao e operacoes de escrita.
class ContactsController extends ChangeNotifier {
  ContactsController({required ContactService contactService})
    : _service = contactService;

  static const Duration _searchDebounce = Duration(milliseconds: 350);

  final ContactService _service;

  final List<Contact> _contacts = [];
  bool _isLoading = false;
  bool _isLoadingMore = false;
  String? _errorMessage;
  String _search = '';
  int _page = 1;
  int _pages = 1;
  int _total = 0;
  Timer? _debounce;
  bool _disposed = false;

  List<Contact> get contacts => List.unmodifiable(_contacts);
  bool get isLoading => _isLoading;
  bool get isLoadingMore => _isLoadingMore;
  String? get errorMessage => _errorMessage;
  String get search => _search;
  int get total => _total;
  bool get hasMore => _page < _pages;
  bool get isEmpty => !_isLoading && _contacts.isEmpty;
  bool get isSearching => _search.trim().isNotEmpty;

  /// Primeira carga / recarga completa a partir da pagina 1.
  Future<void> load() async {
    _isLoading = true;
    _errorMessage = null;
    _safeNotify();

    try {
      final result = await _service.list(
        page: 1,
        pageSize: ApiConfig.pageSize,
        search: _search,
      );
      _contacts
        ..clear()
        ..addAll(result.items);
      _page = result.page;
      _pages = result.pages;
      _total = result.total;
    } on ApiException catch (error) {
      // O 401 ja e tratado globalmente pelo ApiClient (redireciona ao login).
      if (!error.isUnauthorized) _errorMessage = error.message;
    } finally {
      _isLoading = false;
      _safeNotify();
    }
  }

  /// Carrega a proxima pagina (scroll infinito).
  Future<void> loadMore() async {
    if (_isLoading || _isLoadingMore || !hasMore) return;

    _isLoadingMore = true;
    _safeNotify();

    try {
      final result = await _service.list(
        page: _page + 1,
        pageSize: ApiConfig.pageSize,
        search: _search,
      );
      _contacts.addAll(result.items);
      _page = result.page;
      _pages = result.pages;
      _total = result.total;
    } on ApiException catch (error) {
      if (!error.isUnauthorized) _errorMessage = error.message;
    } finally {
      _isLoadingMore = false;
      _safeNotify();
    }
  }

  /// Busca com debounce, para nao disparar uma chamada por tecla digitada.
  void onSearchChanged(String term) {
    _search = term;
    _debounce?.cancel();
    _debounce = Timer(_searchDebounce, load);
    _safeNotify();
  }

  void clearSearch() {
    if (_search.isEmpty) return;
    _debounce?.cancel();
    _search = '';
    load();
  }

  /// Cria ou atualiza um contato. Devolve `null` em caso de sucesso ou a
  /// mensagem de erro para a tela exibir.
  Future<String?> save(Contact contact) async {
    try {
      if (contact.isPersisted) {
        await _service.update(contact);
      } else {
        await _service.create(contact);
      }
      await load();
      return null;
    } on ApiException catch (error) {
      return error.isUnauthorized ? null : error.message;
    }
  }

  /// Exclui um contato e atualiza a listagem.
  Future<String?> delete(int id) async {
    try {
      await _service.delete(id);
      await load();
      return null;
    } on ApiException catch (error) {
      return error.isUnauthorized ? null : error.message;
    }
  }

  /// Limpa o estado no logout, evitando vazar dados entre usuarios.
  void reset() {
    _debounce?.cancel();
    _contacts.clear();
    _search = '';
    _page = 1;
    _pages = 1;
    _total = 0;
    _errorMessage = null;
    _isLoading = false;
    _isLoadingMore = false;
    _safeNotify();
  }

  void _safeNotify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _debounce?.cancel();
    super.dispose();
  }
}
