import 'package:flutter/foundation.dart';

import 'localization_catalog_store.dart';

/// Persisted app-level locale state for the canonical Research OS shell.
///
/// The controller reuses [LocalizationCatalogStore] as the single source for
/// versioned locale catalogs and local preferences. It never writes drafts or
/// repository files, and it falls back safely when a catalog cannot load.
class AppLocaleController extends ChangeNotifier {
  AppLocaleController({LocalizationCatalogStore? store})
    : _store = store ?? const LocalizationCatalogStore();

  final LocalizationCatalogStore _store;

  static const supportedLocales = LocalizationCatalogStore.supportedLocales;
  static const defaultLocale = 'th';

  String _locale = defaultLocale;
  Map<String, String> _catalog = const <String, String>{};
  bool _loaded = false;
  bool _loading = false;
  Object? _lastError;
  bool _disposed = false;

  String get locale => _locale;
  bool get loaded => _loaded;
  bool get loading => _loading;
  Object? get lastError => _lastError;
  Map<String, String> get catalog => Map<String, String>.unmodifiable(_catalog);

  /// Load the persisted locale and catalog once. Safe to call repeatedly.
  Future<void> ensureLoaded() async {
    if (_loaded || _loading) return;
    await load();
  }

  /// Load the persisted preferred locale and its versioned catalog.
  ///
  /// Unknown persisted values fall back to Thai. If the requested catalog
  /// fails, the controller tries the English fallback catalog; if both fail it
  /// keeps the locale selection and exposes an empty catalog so callers use
  /// their explicit fallback strings.
  Future<void> load() async {
    if (_loading) return;
    _loading = true;
    Object? failure;
    var locale = defaultLocale;
    try {
      final preferred = await _store.loadPreferredLocale();
      if (supportedLocales.contains(preferred)) {
        locale = preferred;
      }
    } on Object catch (error) {
      failure = error;
    }

    var catalog = const <String, String>{};
    var resolvedLocale = locale;
    try {
      catalog = await _store.loadCatalog(locale);
    } on Object catch (error) {
      failure ??= error;
      final fallbackLocale = locale == 'en' ? 'th' : 'en';
      try {
        catalog = await _store.loadCatalog(fallbackLocale);
        resolvedLocale = fallbackLocale;
      } on Object catch (fallbackError) {
        failure = fallbackError;
      }
    }

    _locale = resolvedLocale;
    _catalog = catalog;
    _lastError = failure;
    _loading = false;
    _loaded = true;
    _notify();
  }

  /// Resolve one localized string with optional placeholder substitution.
  String text(
    String key, {
    String? fallback,
    Map<String, Object?> args = const <String, Object?>{},
  }) {
    final value = _catalog[key];
    final template = (value == null || value.trim().isEmpty)
        ? (fallback ?? key)
        : value;
    var resolved = template;
    for (final entry in args.entries) {
      resolved = resolved.replaceAll('{${entry.key}}', '${entry.value}');
    }
    return resolved;
  }

  /// Persist and activate a supported locale.
  ///
  /// Returns false without changing state when the locale is unsupported, the
  /// catalog cannot load, or preferences cannot be saved.
  Future<bool> setLocale(String locale) async {
    if (!supportedLocales.contains(locale)) {
      _lastError = ArgumentError.value(locale, 'locale', 'Unsupported locale');
      return false;
    }
    if (locale == _locale && _loaded) return true;
    try {
      final catalog = await _store.loadCatalog(locale);
      await _store.savePreferredLocale(locale);
      _locale = locale;
      _catalog = catalog;
      _lastError = null;
      _loaded = true;
      _notify();
      return true;
    } on Object catch (error) {
      _lastError = error;
      return false;
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
