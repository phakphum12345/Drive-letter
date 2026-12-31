import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:research_os_flutter/src/features/localization/localization_catalog_store.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() async {
    SharedPreferences.setMockInitialValues(<String, Object>{});
    await SharedPreferences.getInstance();
  });

  test(
    'validator reports missing, empty, placeholder and unknown findings',
    () {
      final issues = LocalizationCatalogValidator.validate(
        <String, String>{
          'one': 'One',
          'two': 'Two {count}',
          'three': 'Three',
          'four': 'Four',
        },
        <String, String>{
          'one': ' ',
          'two': 'Two {total}',
          'three': 'Three',
          'extra': 'Extra',
        },
      );
      final codes = issues.map((issue) => '${issue.code}:${issue.key}').toSet();
      expect(
        codes,
        containsAll(<String>[
          'empty_value:one',
          'placeholder_mismatch:two',
          'missing_key:four',
          'unknown_key:extra',
        ]),
      );
    },
  );

  test(
    'runtime catalog falls back to source and interpolates arguments',
    () async {
      const store = LocalizationCatalogStore();
      final thai = await store.loadRuntimeCatalog('th');
      expect(thai.text('nav.research'), 'งานวิจัย');
      final english = await store.loadRuntimeCatalog('en');
      expect(
        english.text(
          'research.result_count',
          arguments: <String, String>{'count': '3'},
        ),
        '3 results',
      );
      final fallback = LocalizationRuntimeCatalog(
        locale: 'th',
        source: <String, String>{'fallback': 'Source text'},
        target: <String, String>{'fallback': ' '},
      );
      expect(fallback.text('fallback'), 'Source text');
      expect(() => fallback.text('missing'), throwsArgumentError);
    },
  );

  test('validated catalog and draft reset preserve bundled strings', () async {
    const store = LocalizationCatalogStore();
    final catalog = await store.loadValidatedCatalog('th');
    expect(catalog['nav.research'], 'งานวิจัย');
    await store.saveDraft('en', <String, String>{'nav.research': 'Draft'});
    expect(await store.loadDraft('en'), isNotNull);
    await store.clearDraft('en');
    expect(await store.loadDraft('en'), isNull);
  });
}
