import 'package:flutter/material.dart';
import 'package:provider/provider.dart';

import '../../core/validators.dart';
import '../../models/contact.dart';
import '../../state/contacts_controller.dart';
import '../../widgets/app_feedback.dart';

/// Formulario de inclusao e alteracao de contato.
///
/// Recebe `null` para criar um novo contato ou o [Contact] existente para
/// editar. Devolve `true` ao chamador quando a gravacao ocorreu.
class ContactFormScreen extends StatefulWidget {
  const ContactFormScreen({super.key, this.contact});

  final Contact? contact;

  bool get isEditing => contact != null;

  @override
  State<ContactFormScreen> createState() => _ContactFormScreenState();
}

class _ContactFormScreenState extends State<ContactFormScreen> {
  final _formKey = GlobalKey<FormState>();
  late final TextEditingController _name;
  late final TextEditingController _email;
  late final TextEditingController _phone;
  late final TextEditingController _company;
  late final TextEditingController _notes;
  bool _isSaving = false;

  @override
  void initState() {
    super.initState();
    final contact = widget.contact;
    _name = TextEditingController(text: contact?.name ?? '');
    _email = TextEditingController(text: contact?.email ?? '');
    _phone = TextEditingController(text: contact?.phone ?? '');
    _company = TextEditingController(text: contact?.company ?? '');
    _notes = TextEditingController(text: contact?.notes ?? '');
  }

  @override
  void dispose() {
    _name.dispose();
    _email.dispose();
    _phone.dispose();
    _company.dispose();
    _notes.dispose();
    super.dispose();
  }

  Future<void> _save() async {
    FocusScope.of(context).unfocus();
    if (!(_formKey.currentState?.validate() ?? false)) return;

    setState(() => _isSaving = true);

    final base = widget.contact ?? const Contact.novo();
    final payload = base.copyWith(
      name: _name.text,
      email: _email.text,
      phone: _phone.text,
      company: _company.text,
      notes: _notes.text,
    );

    final error = await context.read<ContactsController>().save(payload);

    if (!mounted) return;
    setState(() => _isSaving = false);

    if (error != null) {
      AppFeedback.error(context, error);
      return;
    }

    AppFeedback.success(
      context,
      widget.isEditing ? 'Contato atualizado.' : 'Contato criado.',
    );
    Navigator.of(context).pop(true);
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      appBar: AppBar(
        title: Text(widget.isEditing ? 'Editar contato' : 'Novo contato'),
      ),
      body: SafeArea(
        child: AbsorbPointer(
          absorbing: _isSaving,
          child: SingleChildScrollView(
            padding: const EdgeInsets.all(20),
            child: Center(
              child: ConstrainedBox(
                constraints: const BoxConstraints(maxWidth: 560),
                child: Form(
                  key: _formKey,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      TextFormField(
                        controller: _name,
                        textCapitalization: TextCapitalization.words,
                        textInputAction: TextInputAction.next,
                        autofocus: !widget.isEditing,
                        decoration: const InputDecoration(
                          labelText: 'Nome *',
                          prefixIcon: Icon(Icons.person_outline),
                        ),
                        validator: (value) =>
                            Validators.required(
                              value,
                              message: 'Informe o nome do contato.',
                            ) ??
                            Validators.maxLength(value, 150),
                      ),
                      const SizedBox(height: 16),
                      TextFormField(
                        controller: _email,
                        keyboardType: TextInputType.emailAddress,
                        textInputAction: TextInputAction.next,
                        decoration: const InputDecoration(
                          labelText: 'E-mail',
                          prefixIcon: Icon(Icons.alternate_email),
                        ),
                        validator: (value) => Validators.email(value),
                      ),
                      const SizedBox(height: 16),
                      TextFormField(
                        controller: _phone,
                        keyboardType: TextInputType.phone,
                        textInputAction: TextInputAction.next,
                        decoration: const InputDecoration(
                          labelText: 'Telefone',
                          prefixIcon: Icon(Icons.phone_outlined),
                        ),
                        validator: (value) => Validators.maxLength(value, 30),
                      ),
                      const SizedBox(height: 16),
                      TextFormField(
                        controller: _company,
                        textCapitalization: TextCapitalization.words,
                        textInputAction: TextInputAction.next,
                        decoration: const InputDecoration(
                          labelText: 'Empresa',
                          prefixIcon: Icon(Icons.business_outlined),
                        ),
                        validator: (value) => Validators.maxLength(value, 150),
                      ),
                      const SizedBox(height: 16),
                      TextFormField(
                        controller: _notes,
                        minLines: 3,
                        maxLines: 6,
                        textCapitalization: TextCapitalization.sentences,
                        decoration: const InputDecoration(
                          labelText: 'Observacoes',
                          alignLabelWithHint: true,
                          prefixIcon: Icon(Icons.notes_outlined),
                        ),
                        validator: (value) => Validators.maxLength(value, 5000),
                      ),
                      const SizedBox(height: 28),
                      FilledButton.icon(
                        onPressed: _isSaving ? null : _save,
                        style: FilledButton.styleFrom(
                          minimumSize: const Size.fromHeight(50),
                        ),
                        icon: _isSaving
                            ? const SizedBox(
                                height: 18,
                                width: 18,
                                child: CircularProgressIndicator(
                                  strokeWidth: 2.5,
                                  color: Colors.white,
                                ),
                              )
                            : const Icon(Icons.save_outlined),
                        label: Text(_isSaving ? 'Salvando...' : 'Salvar'),
                      ),
                      const SizedBox(height: 8),
                      TextButton(
                        onPressed: _isSaving
                            ? null
                            : () => Navigator.of(context).pop(false),
                        child: const Text('Cancelar'),
                      ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
