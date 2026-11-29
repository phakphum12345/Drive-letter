import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:research_os_flutter/src/api/research_os_api_client.dart';
import 'package:research_os_flutter/src/features/brain_skills/brain_skills_page.dart';

class _BrainTestClient extends ResearchOSApiClient {
  _BrainTestClient({this.deniedStatusCode = 200, this.includeMetrics = true})
      : super(
          baseUrl: 'http://127.0.0.1:8787',
        );

  final int deniedStatusCode;
  final bool includeMetrics;

  @override
  Future<Map<String, dynamic>> getFriendArchitecture() async {
    if (deniedStatusCode != 200) {
      throw ResearchOSApiException(
        'Research OS API error $deniedStatusCode: ${deniedStatusCode == 403 ? 'owner_required' : deniedStatusCode == 401 ? 'authentication_required' : 'upstream_internal_detail'}',
        statusCode: deniedStatusCode,
      );
    }
    return <String, dynamic>{
      if (includeMetrics) 'brain_profiles': <String, dynamic>{
        '1^3': 1,
        '3^3': 27,
        '6^3': 216,
        '6^6': 46656,
      },
      if (includeMetrics) 'providers': <String>['local', 'cloud'],
      'skill_catalog': <Map<String, dynamic>>[
        <String, dynamic>{
          'name': 'application_development',
          'domain': 'engineering',
          'description': 'Governed application lifecycle guidance.',
          'instructions_available': true,
          'protocol_id': 'ROS-APP-DEV-001',
          'protocol_version': '1.0.0',
        },
        <String, dynamic>{
          'name': 'analysis',
          'domain': 'reasoning',
          'description': 'Analyze goals, constraints, and evidence.',
          'instructions_available': false,
          'protocol_id': '',
          'protocol_version': '',
        },
      ],
    };
  }
}

void main() {
  testWidgets('Brain Skills page shows authenticated Friend catalog metadata', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: BrainSkillsPage(apiClient: _BrainTestClient()),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Brain Skills'), findsOneWidget);
    expect(find.text('4'), findsOneWidget);
    expect(find.text('2'), findsNWidgets(2));
    expect(find.text('application_development'), findsOneWidget);
    expect(find.text('analysis'), findsOneWidget);
    expect(find.text('ROS-APP-DEV-001\nv1.0.0'), findsOneWidget);
    expect(find.textContaining('does not activate Skills'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Brain Skills page does not invent metrics when runtime fields are absent', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: BrainSkillsPage(
          apiClient: _BrainTestClient(includeMetrics: false),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Unavailable'), findsNWidgets(2));
    expect(find.text('2'), findsOneWidget);
    expect(find.text('application_development'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Brain Skills page preserves metrics and reports owner permission denial', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: BrainSkillsPage(
          apiClient: _BrainTestClient(deniedStatusCode: 403),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Unavailable'), findsNWidgets(3));
    expect(find.text('Permission denied'), findsOneWidget);
    expect(find.textContaining('owner_required'), findsNothing);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Brain Skills page asks unauthenticated users to sign in', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: BrainSkillsPage(
          apiClient: _BrainTestClient(deniedStatusCode: 401),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Unavailable'), findsNWidgets(3));
    expect(find.text('Sign in required'), findsOneWidget);
    expect(find.textContaining('authentication_required'), findsNothing);
    expect(tester.takeException(), isNull);
  });
  testWidgets('Brain Skills page hides unexpected runtime error details', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: BrainSkillsPage(
          apiClient: _BrainTestClient(deniedStatusCode: 503),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('Runtime metadata unavailable'), findsOneWidget);
    expect(find.textContaining('upstream_internal_detail'), findsNothing);
    expect(tester.takeException(), isNull);
  });

}
