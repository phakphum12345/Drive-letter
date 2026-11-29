import 'package:material_ui/material_ui.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:research_os_flutter/src/api/research_os_api_client.dart';
import 'package:research_os_flutter/src/features/brain_skills/brain_skills_page.dart';

class _BrainTestClient extends ResearchOSApiClient {
  _BrainTestClient({this.denyRuntimeStatus = false})
      : super(
          baseUrl: 'http://127.0.0.1:8787',
        );

  final bool denyRuntimeStatus;

  @override
  Future<Map<String, dynamic>> getBrainCapacity() async =>
      <String, dynamic>{'capacity': 36};

  @override
  Future<Map<String, dynamic>> getBrainSkills() async =>
      <String, dynamic>{'skills': <String>['analysis', 'chat', 'research']};

  @override
  Future<Map<String, dynamic>> getBrainProviders() async =>
      <String, dynamic>{'providers': <String>['local', 'cloud']};

  @override
  Future<Map<String, dynamic>> getFriendArchitecture() async {
    if (denyRuntimeStatus) {
      throw const ResearchOSApiException(
        'Research OS API error 403: owner_required',
        statusCode: 403,
      );
    }
    return <String, dynamic>{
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
    expect(find.text('36'), findsOneWidget);
    expect(find.text('2'), findsOneWidget);
    expect(find.text('application_development'), findsOneWidget);
    expect(find.text('analysis'), findsOneWidget);
    expect(find.text('ROS-APP-DEV-001\nv1.0.0'), findsOneWidget);
    expect(find.textContaining('does not activate Skills'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Brain Skills page preserves metrics and reports owner permission denial', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: BrainSkillsPage(
          apiClient: _BrainTestClient(denyRuntimeStatus: true),
        ),
      ),
    );

    await tester.pumpAndSettle();

    expect(find.text('36'), findsOneWidget);
    expect(find.text('2'), findsOneWidget);
    expect(find.text('Permission denied'), findsOneWidget);
    expect(find.textContaining('owner_required'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });
}
