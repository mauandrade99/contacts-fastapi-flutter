import 'package:flutter/foundation.dart';

import 'user.dart' show initialsOf;

@immutable
class Contact {
  const Contact({
    required this.id,
    required this.name,
    this.email,
    this.phone,
    this.company,
    this.notes,
    this.createdBy,
    this.createdAt,
    this.updatedAt,
  });

  /// Contato ainda nao persistido (usado pelo formulario de inclusao).
  const Contact.novo()
    : id = 0,
      name = '',
      email = null,
      phone = null,
      company = null,
      notes = null,
      createdBy = null,
      createdAt = null,
      updatedAt = null;

  final int id;
  final String name;
  final String? email;
  final String? phone;
  final String? company;
  final String? notes;
  final int? createdBy;
  final DateTime? createdAt;
  final DateTime? updatedAt;

  factory Contact.fromJson(Map<String, dynamic> json) => Contact(
    id: json['id'] as int,
    name: json['name'] as String? ?? '',
    email: json['email'] as String?,
    phone: json['phone'] as String?,
    company: json['company'] as String?,
    notes: json['notes'] as String?,
    createdBy: json['created_by'] as int?,
    createdAt: DateTime.tryParse(json['created_at'] as String? ?? ''),
    updatedAt: DateTime.tryParse(json['updated_at'] as String? ?? ''),
  );

  /// Payload aceito pelo backend em POST/PUT (campos vazios viram `null`).
  Map<String, dynamic> toRequestJson() => {
    'name': name.trim(),
    'email': nullIfBlank(email),
    'phone': nullIfBlank(phone),
    'company': nullIfBlank(company),
    'notes': nullIfBlank(notes),
  };

  static String? nullIfBlank(String? value) {
    if (value == null) return null;
    final trimmed = value.trim();
    return trimmed.isEmpty ? null : trimmed;
  }

  /// Iniciais para o avatar da lista.
  String get initials => initialsOf(name);

  bool get isPersisted => id > 0;

  Contact copyWith({
    String? name,
    String? email,
    String? phone,
    String? company,
    String? notes,
  }) => Contact(
    id: id,
    name: name ?? this.name,
    email: email ?? this.email,
    phone: phone ?? this.phone,
    company: company ?? this.company,
    notes: notes ?? this.notes,
    createdBy: createdBy,
    createdAt: createdAt,
    updatedAt: updatedAt,
  );
}
