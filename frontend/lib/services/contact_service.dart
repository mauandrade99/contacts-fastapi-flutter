import 'package:dio/dio.dart';

import '../models/contact.dart';
import '../models/paginated_result.dart';
import 'api_client.dart';

/// CRUD de contatos contra `/api/v1/contacts`.
class ContactService {
  ContactService({required ApiClient apiClient}) : _api = apiClient;

  final ApiClient _api;

  Future<PaginatedResult<Contact>> list({
    int page = 1,
    int pageSize = 20,
    String? search,
    CancelToken? cancelToken,
  }) async {
    try {
      final response = await _api.get<Map<String, dynamic>>(
        '/contacts',
        queryParameters: {
          'page': page,
          'page_size': pageSize,
          if (search != null && search.trim().isNotEmpty) 'search': search.trim(),
        },
        cancelToken: cancelToken,
      );
      return PaginatedResult.fromJson(response.data ?? const {}, Contact.fromJson);
    } catch (error) {
      throw asApiException(error);
    }
  }

  Future<Contact> getById(int id) async {
    try {
      final response = await _api.get<Map<String, dynamic>>('/contacts/$id');
      return Contact.fromJson(response.data ?? const {});
    } catch (error) {
      throw asApiException(error);
    }
  }

  Future<Contact> create(Contact contact) async {
    try {
      final response = await _api.post<Map<String, dynamic>>(
        '/contacts',
        data: contact.toRequestJson(),
      );
      return Contact.fromJson(response.data ?? const {});
    } catch (error) {
      throw asApiException(error);
    }
  }

  Future<Contact> update(Contact contact) async {
    try {
      final response = await _api.put<Map<String, dynamic>>(
        '/contacts/${contact.id}',
        data: contact.toRequestJson(),
      );
      return Contact.fromJson(response.data ?? const {});
    } catch (error) {
      throw asApiException(error);
    }
  }

  Future<void> delete(int id) async {
    try {
      await _api.delete<void>('/contacts/$id');
    } catch (error) {
      throw asApiException(error);
    }
  }
}
