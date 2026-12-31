import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// One catalog quality finding shared by the runtime loader and the editor.
class LocalizationCatalogIssue {
  const LocalizationCatalogIssue(this.key, this.code, this.message);

  final String key;
  final String code;
  final String message;

  @override
  String toString() => message;
}

/// Validates a target catalog against the English source contract.
class LocalizationCatalogValidator {
  const LocalizationCatalogValidator._();

  static final RegExp _placeholder = RegExp(r'\{([A-Za-z_][A-Za-z0-9_.-]*)\}');

  static List<String> placeholders(String value) {
    final values =
        _placeholder.allMatches(value).map((match) => match.group(1)!).toList()
          ..sort();
    return values;
  }

  static List<LocalizationCatalogIssue> validate(
    Map<String, String> source,
    Map<String, String> target,
  ) {
    final issues = <LocalizationCatalogIssue>[];
    for (final entry in source.entries) {
      final key = entry.key;
      if (!target.containsKey(key)) {
        issues.add(
          LocalizationCatalogIssue(key, 'missing_key', 'Missing key: $key'),
        );
        continue;
      }
      final value = target[key]!;
      if (value.trim().isEmpty) {
        issues.add(
          LocalizationCatalogIssue(
            key,
            'empty_value',
            'Empty translation: $key',
          ),
        );
      }
      final sourceVars = placeholders(entry.value);
      final targetVars = placeholders(value);
      if (sourceVars.join('\u0000') != targetVars.join('\u0000')) {
        issues.add(
          LocalizationCatalogIssue(
            key,
            'placeholder_mismatch',
            'Placeholder mismatch: $key',
          ),
        );
      }
    }
    for (final key in target.keys) {
      if (!source.containsKey(key)) {
        issues.add(
          LocalizationCatalogIssue(key, 'unknown_key', 'Unknown key: $key'),
        );
      }
    }
    return issues;
  }
}

/// Typed runtime lookup with deterministic fallback to the source locale.
class LocalizationRuntimeCatalog {
  LocalizationRuntimeCatalog({
    required this.locale,
    required Map<String, String> source,
    required Map<String, String> target,
  }) : _source = Map<String, String>.unmodifiable(source),
       _target = Map<String, String>.unmodifiable(target);

  final String locale;
  final Map<String, String> _source;
  final Map<String, String> _target;

  String text(String key, {Map<String, String>? arguments}) {
    final value = _target[key]?.trim().isNotEmpty == true
        ? _target[key]!
        : _source[key];
    if (value == null) {
      throw ArgumentError.value(key, 'key', 'Unknown localization key');
    }
    if (arguments == null || arguments.isEmpty) return value;
    return value.replaceAllMapped(
      RegExp(r'\{([A-Za-z_][A-Za-z0-9_.-]*)\}'),
      (match) => arguments[match.group(1)] ?? match.group(0)!,
    );
  }
}

/// Loads versioned locale catalogs and stores user drafts locally only.
class LocalizationCatalogStore {
  const LocalizationCatalogStore();

  static const supportedLocales = <String>['en', 'th'];
  static const _localePreferenceKey = 'research_os.locale';
  static const _draftPrefix = 'research_os.localization.draft.';

  Future<String> loadPreferredLocale() async {
    final preferences = await SharedPreferences.getInstance();
    final locale = preferences.getString(_localePreferenceKey) ?? 'th';
    return supportedLocales.contains(locale) ? locale : 'th';
  }

  Future<void> savePreferredLocale(String locale) async {
    if (!supportedLocales.contains(locale)) {
      throw ArgumentError.value(locale, 'locale', 'Unsupported locale');
    }
    final preferences = await SharedPreferences.getInstance();
    await preferences.setString(_localePreferenceKey, locale);
  }

  Future<Map<String, String>> loadCatalog(String locale) async {
    if (!supportedLocales.contains(locale)) {
      throw ArgumentError.value(locale, 'locale', 'Unsupported locale');
    }
    final raw = await rootBundle.loadString('assets/locales/$locale.json');
    final decoded = jsonDecode(raw);
    if (decoded is! Map<String, dynamic> ||
        decoded.values.any((value) => value is! String)) {
      throw const FormatException(
        'Locale catalog must be a JSON object of strings.',
      );
    }
    return decoded.map((key, value) => MapEntry(key, value as String));
  }

  /// Loads a bundled catalog and rejects any catalog that fails validation.
  Future<Map<String, String>> loadValidatedCatalog(String locale) async {
    final source = await loadCatalog('en');
    final target = await loadCatalog(locale);
    final issues = LocalizationCatalogValidator.validate(source, target);
    if (issues.isNotEmpty) {
      throw FormatException(
        'Locale catalog "$locale" failed quality validation: '
        '${issues.map((issue) => issue.message).join('; ')}',
      );
    }
    return target;
  }

  /// Builds the typed runtime catalog used by product surfaces.
  Future<LocalizationRuntimeCatalog> loadRuntimeCatalog(String locale) async {
    final source = await loadCatalog('en');
    final target = await loadValidatedCatalog(locale);
    return LocalizationRuntimeCatalog(
      locale: locale,
      source: source,
      target: target,
    );
  }

  Future<Map<String, String>?> loadDraft(String locale) async {
    final preferences = await SharedPreferences.getInstance();
    final raw = preferences.getString('$_draftPrefix$locale');
    if (raw == null) return null;
    try {
      final decoded = jsonDecode(raw);
      if (decoded is! Map<String, dynamic> ||
          decoded.values.any((value) => value is! String)) {
        return null;
      }
      return decoded.map((key, value) => MapEntry(key, value as String));
    } on FormatException {
      return null;
    }
  }

  Future<void> saveDraft(String locale, Map<String, String> draft) async {
    if (!supportedLocales.contains(locale)) {
      throw ArgumentError.value(locale, 'locale', 'Unsupported locale');
    }
    final preferences = await SharedPreferences.getInstance();
    await preferences.setString(
      '$_draftPrefix$locale',
      const JsonEncoder.withIndent('  ').convert(draft),
    );
  }

  Future<void> clearDraft(String locale) async {
    final preferences = await SharedPreferences.getInstance();
    await preferences.remove('$_draftPrefix$locale');
  }
}
