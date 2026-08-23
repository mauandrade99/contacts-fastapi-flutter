import 'package:contacts_app/core/validators.dart';
import 'package:contacts_app/models/contact.dart';
import 'package:contacts_app/models/paginated_result.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  group('Validators', () {
    test('nome e obrigatorio', () {
      expect(Validators.required(''), isNotNull);
      expect(Validators.required('   '), isNotNull);
      expect(Validators.required('Joao'), isNull);
    });

    test('e-mail opcional aceita vazio e recusa formato invalido', () {
      expect(Validators.email(''), isNull);
      expect(Validators.email(null), isNull);
      expect(Validators.email('joao@email.com'), isNull);
      expect(Validators.email('joao@'), isNotNull);
      expect(Validators.email('sem-arroba'), isNotNull);
    });

    test('e-mail obrigatorio recusa vazio', () {
      expect(Validators.email('', isRequired: true), isNotNull);
    });

    test('nova senha segue a mesma politica do backend', () {
      expect(Validators.newPassword(''), isNotNull);
      expect(Validators.newPassword('curta'), isNotNull);
      expect(Validators.newPassword('x' * 73), isNotNull);
      expect(Validators.newPassword('NovaSenhaSegura1'), isNull);
    });

    test('confirmacao precisa coincidir com a nova senha', () {
      expect(Validators.confirmPassword('', 'NovaSenha1'), isNotNull);
      expect(Validators.confirmPassword('Outra1234', 'NovaSenha1'), isNotNull);
      expect(Validators.confirmPassword('NovaSenha1', 'NovaSenha1'), isNull);
    });

    test('codigo de recuperacao aceita apenas 6 digitos', () {
      expect(Validators.resetCode(''), isNotNull);
      expect(Validators.resetCode('12345'), isNotNull);
      expect(Validators.resetCode('1234567'), isNotNull);
      expect(Validators.resetCode('12a456'), isNotNull);
      expect(Validators.resetCode('483921'), isNull);
      expect(Validators.resetCode('  483921  '), isNull);
    });
  });

  group('Contact', () {
    test('converte o JSON da API', () {
      final contact = Contact.fromJson({
        'id': 7,
        'name': 'Joao Silva',
        'email': 'joao@email.com',
        'phone': '11999999999',
        'company': 'Empresa XPTO',
        'notes': null,
        'created_by': 1,
        'created_at': '2026-08-23T12:00:00+00:00',
        'updated_at': '2026-08-23T12:00:00+00:00',
      });

      expect(contact.id, 7);
      expect(contact.name, 'Joao Silva');
      expect(contact.initials, 'JS');
      expect(contact.notes, isNull);
      expect(contact.isPersisted, isTrue);
    });

    test('campos em branco viram null no payload enviado a API', () {
      const contact = Contact(id: 0, name: '  Maria  ', email: '   ', phone: '');

      final payload = contact.toRequestJson();

      expect(payload['name'], 'Maria');
      expect(payload['email'], isNull);
      expect(payload['phone'], isNull);
    });
  });

  group('PaginatedResult', () {
    test('interpreta o envelope de paginacao', () {
      final page = PaginatedResult.fromJson({
        'items': [
          {'id': 1, 'name': 'A'},
          {'id': 2, 'name': 'B'},
        ],
        'total': 5,
        'page': 1,
        'page_size': 2,
        'pages': 3,
      }, Contact.fromJson);

      expect(page.items, hasLength(2));
      expect(page.total, 5);
      expect(page.hasMore, isTrue);
    });
  });
}
