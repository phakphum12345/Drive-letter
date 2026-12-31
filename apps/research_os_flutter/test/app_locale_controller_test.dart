import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:research_os_flutter/src/api/research_os_api_client.dart';
import 'package:research_os_flutter/src/app_shell.dart';
import 'package:research_os_flutter/src/features/localization/app_locale_controller.dart';
import 'package:research_os_flutter/src/features/localization/localization_catalog_store.dart';

class _FakeLocaleStore extends LocalizationCatalogStore {
  _FakeLocaleStore({
    this.preferred = 'th',
    Map<String, Map<String, String>>? catalogs,
    Set<String> failCatalogFor = const <String>{},
    this.failSave = false,
  }) : catalogs = catalogs ?? _defaultCatalogs(),
       failCatalogFor = Set<String>.from(failCatalogFor);

  final Map<String, Map<String, String>> catalogs;
  final Set<String> failCatalogFor;
  final bool failSave;
  String preferred;

  static Map<String, Map<String, String>> _defaultCatalogs() =>
      <String, Map<String, String>>{
        'en': <String, String>{
          'app.title': 'Research OS',
          'nav.research': 'Research',
          'nav.evidence': 'Evidence',
          'nav.workspace': 'Workspace',
          'nav.providers': 'Providers',
          'auth.sign_out': 'Sign out',
          'settings.language': 'Language',
          'research.result_count': '{count} results',
        },
        'th': <String, String>{
          'app.title': 'Research OS',
          'nav.research': 'งานวิจัย',
          'nav.evidence': 'หลักฐาน',
          'nav.workspace': 'พื้นที่ทำงาน',
          'nav.providers': 'ผู้ให้บริการ',
          'auth.sign_out': 'ออกจากระบบ',
          'settings.language': 'ภาษา',
          'research.result_count': '{count} รายการ',
        },
      };

  @override
  Future<String> loadPreferredLocale() async => preferred;

  @override
  Future<void> savePreferredLocale(String locale) async {
    if (!LocalizationCatalogStore.supportedLocales.contains(locale)) {
      throw ArgumentError.value(locale, 'locale', 'Unsupported locale');
    }
    if (failSave) throw StateError('preference write failed');
    preferred = locale;
  }

  @override
  Future<Map<String, String>> loadCatalog(String locale) async {
    if (!LocalizationCatalogStore.supportedLocales.contains(locale)) {
      throw ArgumentError.value(locale, 'locale', 'Unsupported locale');
    }
    if (failCatalogFor.contains(locale)) {
      throw StateError('catalog unavailable: $locale');
    }
    return Map<String, String>.from(catalogs[locale] ?? <String, String>{});
  }
}

class _ShellApiClient extends ResearchOSApiClient {
  _ShellApiClient() : super(baseUrl: 'http://127.0.0.1:8787');

  @override
  Future<Map<String, dynamic>> getHealth() async => <String, dynamic>{
    'status': 'ok',
  };

  @override
  Future<Map<String, dynamic>> getProviders() async => <String, dynamic>{
    'active': 'gemini',
    'providers': <String>['gemini'],
  };

  @override
  Future<Map<String, dynamic>> getKnowledgeArtifacts() async =>
      <String, dynamic>{'artifacts': <Map<String, dynamic>>[]};

  @override
  Future<Map<String, dynamic>> getKnowledgeGraph() async => <String, dynamic>{
    'nodes': <Map<String, dynamic>>[],
    'edges': <Map<String, dynamic>>[],
  };

  @override
  Future<Map<String, dynamic>> getGitHubDashboard({
    String? repository,
    String? accountId,
  }) async => <String, dynamic>{
    'account_id': accountId,
    'repository': repository,
    'workflow_runs': <Map<String, dynamic>>[],
    'commits': <Map<String, dynamic>>[],
    'pull_requests': <Map<String, dynamic>>[],
  };

  @override
  void close() {}
}

void main() {
  test(
    'loads persisted locale, resolves keys and fills placeholders',
    () async {
      final store = _FakeLocaleStore(preferred: 'th');
      final controller = AppLocaleController(store: store);
      addTearDown(controller.dispose);

      await controller.ensureLoaded();

      expect(controller.locale, 'th');
      expect(controller.text('nav.research'), 'งานวิจัย');
      expect(
        controller.text(
          'research.result_count',
          args: <String, Object?>{'count': 3},
        ),
        '3 รายการ',
      );
      expect(controller.text('missing.key', fallback: 'Fallback'), 'Fallback');
    },
  );

  test(
    'setLocale persists selection and updates catalog consistently',
    () async {
      final store = _FakeLocaleStore(preferred: 'th');
      final controller = AppLocaleController(store: store);
      addTearDown(controller.dispose);
      await controller.ensureLoaded();

      expect(await controller.setLocale('en'), isTrue);
      expect(controller.locale, 'en');
      expect(controller.text('nav.research'), 'Research');
      expect(store.preferred, 'en');

      expect(await controller.setLocale('fr'), isFalse);
      expect(controller.locale, 'en');
      expect(store.preferred, 'en');
    },
  );

  test(
    'falls back safely when preferred or selected catalog is unavailable',
    () async {
      final store = _FakeLocaleStore(
        preferred: 'th',
        failCatalogFor: const <String>{'th'},
      );
      final controller = AppLocaleController(store: store);
      addTearDown(controller.dispose);

      await controller.ensureLoaded();
      expect(controller.locale, 'en');
      expect(controller.text('nav.research'), 'Research');
      expect(controller.lastError, isNotNull);

      store.failCatalogFor.clear();
      await controller.load();
      expect(await controller.setLocale('th'), isTrue);
      expect(controller.locale, 'th');

      final failingSave = _FakeLocaleStore(preferred: 'th', failSave: true);
      final second = AppLocaleController(store: failingSave);
      addTearDown(second.dispose);
      await second.ensureLoaded();
      expect(await second.setLocale('en'), isFalse);
      expect(second.locale, 'th');
      expect(second.lastError, isNotNull);
    },
  );

  testWidgets('shell loads locale, switches labels and persists from sidebar', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(1440, 1000);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final store = _FakeLocaleStore(preferred: 'th');
    final controller = AppLocaleController(store: store);
    addTearDown(controller.dispose);
    var logoutCount = 0;

    await tester.pumpWidget(
      MaterialApp(
        home: ResearchOSAppShell(
          apiClient: _ShellApiClient(),
          localeController: controller,
          onLogout: () async {
            logoutCount++;
          },
        ),
      ),
    );
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    await tester.tap(find.byKey(const Key('toggle-desktop-sidebar-v2')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(find.text('งานวิจัย'), findsOneWidget);
    expect(find.text('หลักฐาน'), findsOneWidget);
    expect(find.text('ออกจากระบบ'), findsOneWidget);
    expect(find.byKey(const Key('research-os-locale-toggle')), findsOneWidget);

    await tester.tap(find.byKey(const Key('research-os-locale-toggle')));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 300));

    expect(controller.locale, 'en');
    expect(store.preferred, 'en');
    expect(find.text('Research'), findsOneWidget);
    expect(find.text('Evidence'), findsOneWidget);
    expect(find.text('Sign out'), findsOneWidget);
    expect(find.text('ออกจากระบบ'), findsNothing);

    await tester.tap(find.byKey(const Key('v2-nav-1')));
    await tester.pump();
    expect(logoutCount, 0);
    expect(tester.takeException(), isNull);
  });
}
