/// Envelope de paginacao devolvido pela API (`items`, `total`, `page`, ...).
class PaginatedResult<T> {
  const PaginatedResult({
    required this.items,
    required this.total,
    required this.page,
    required this.pageSize,
    required this.pages,
  });

  final List<T> items;
  final int total;
  final int page;
  final int pageSize;
  final int pages;

  bool get hasMore => page < pages;

  factory PaginatedResult.fromJson(
    Map<String, dynamic> json,
    T Function(Map<String, dynamic>) itemBuilder,
  ) {
    final rawItems = json['items'] as List<dynamic>? ?? const [];
    return PaginatedResult<T>(
      items: rawItems
          .map((item) => itemBuilder(Map<String, dynamic>.from(item as Map)))
          .toList(growable: false),
      total: json['total'] as int? ?? 0,
      page: json['page'] as int? ?? 1,
      pageSize: json['page_size'] as int? ?? 0,
      pages: json['pages'] as int? ?? 0,
    );
  }
}
