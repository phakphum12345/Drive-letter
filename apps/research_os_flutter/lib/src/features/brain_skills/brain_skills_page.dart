import 'package:material_ui/material_ui.dart';

import '../../api/research_os_api_client.dart';
import '../../ui/enterprise_components.dart';

class BrainSkillsPage extends StatefulWidget {
  const BrainSkillsPage({required this.apiClient, super.key});

  final ResearchOSApiClient apiClient;

  @override
  State<BrainSkillsPage> createState() => _BrainSkillsPageState();
}

class _BrainSkillsPageState extends State<BrainSkillsPage> {
  late Future<_BrainSnapshot> _snapshot;

  @override
  void initState() {
    super.initState();
    _snapshot = _load();
  }

  Future<_BrainSnapshot> _load() async {
    Map<String, dynamic>? architecture;
    String? architectureError;
    int? architectureStatusCode;
    try {
      architecture = await widget.apiClient.getFriendArchitecture();
    } on ResearchOSApiException catch (error) {
      architectureError = error.toString();
      architectureStatusCode = error.statusCode;
    } on Object catch (error) {
      architectureError = error.toString();
    }
    return _BrainSnapshot(
      architecture: architecture,
      architectureError: architectureError,
      architectureStatusCode: architectureStatusCode,
    );
  }

  void _reload() {
    setState(() => _snapshot = _load());
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: LayoutBuilder(
          builder: (context, constraints) {
            return SingleChildScrollView(
              padding: const EdgeInsets.all(20),
              child: ConstrainedBox(
                constraints: BoxConstraints(minHeight: constraints.maxHeight - 40),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: <Widget>[
                    EnterprisePageHeader(
                      title: 'Brain Skills',
                      subtitle: 'ความสามารถ สมรรถนะ และ provider ของ Research OS Brain',
                      icon: Icons.psychology_outlined,
                      actions: <Widget>[
                        OutlinedButton.icon(
                          onPressed: _reload,
                          icon: const Icon(Icons.refresh),
                          label: const Text('Refresh'),
                        ),
                      ],
                    ),
                    const SizedBox(height: 20),
                    FutureBuilder<_BrainSnapshot>(
                      future: _snapshot,
                      builder: (context, snapshot) {
                        if (snapshot.connectionState != ConnectionState.done) {
                          return const Center(child: Padding(
                            padding: EdgeInsets.all(32),
                            child: CircularProgressIndicator(),
                          ));
                        }
                        if (snapshot.hasError) {
                          return Card(
                            child: Padding(
                              padding: const EdgeInsets.all(16),
                              child: Row(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: <Widget>[
                                  const Icon(Icons.error_outline),
                                  const SizedBox(width: 12),
                                  Expanded(
                                    child: Text('โหลด Brain Skills ไม่สำเร็จ: ${snapshot.error}'),
                                  ),
                                ],
                              ),
                            ),
                          );
                        }
                        final data = snapshot.data!;
                        return _BrainContent(snapshot: data);
                      },
                    ),
                  ],
                ),
              ),
            );
          },
        ),
      ),
    );
  }
}

class _BrainContent extends StatelessWidget {
  const _BrainContent({required this.snapshot});

  final _BrainSnapshot snapshot;

  @override
  Widget build(BuildContext context) {
    final catalog = _skillCatalog(snapshot.architecture);
    final architecture = snapshot.architecture ?? const <String, dynamic>{};
    final profileCount = _collectionCount(architecture, const <String>['brain_profiles']);
    final providerCount = _collectionCount(architecture, const <String>['providers']);
    final skillCount = snapshot.architecture == null ? 'Unavailable' : '${catalog.length}';

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: <Widget>[
        Wrap(
          spacing: 12,
          runSpacing: 12,
          children: <Widget>[
            SizedBox(
              width: 220,
              child: EnterpriseStatusTile(
                icon: Icons.memory_outlined,
                title: 'Brain profiles',
                value: profileCount == null ? 'Unavailable' : '$profileCount',
                caption: 'Profiles reported by Friend runtime',
              ),
            ),
            SizedBox(
              width: 220,
              child: EnterpriseStatusTile(
                icon: Icons.auto_awesome_outlined,
                title: 'Friend Skills',
                value: skillCount,
                caption: 'Read-only Owner Friend runtime catalog',
              ),
            ),
            SizedBox(
              width: 220,
              child: EnterpriseStatusTile(
                icon: Icons.hub_outlined,
                title: 'Providers',
                value: providerCount == null ? 'Unavailable' : '$providerCount',
                caption: 'Providers reported by Friend runtime',
              ),
            ),
          ],
        ),
        const SizedBox(height: 20),
        EnterpriseSection(
          title: 'Friend runtime Skill catalog',
          subtitle: 'Read-only metadata from the authenticated Owner Friend runtime. This page does not activate Skills or expose executable handlers.',
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(12),
              child: snapshot.architectureError != null
                  ? ListTile(
                      leading: Icon(
                        snapshot.architectureStatusCode == 403
                            ? Icons.lock_outline
                            : Icons.cloud_off_outlined,
                      ),
                      title: Text(
                        snapshot.architectureStatusCode == 403
                            ? 'Permission denied'
                            : snapshot.architectureStatusCode == 401
                                ? 'Sign in required'
                                : 'Runtime metadata unavailable',
                      ),
                      subtitle: Text(
                        snapshot.architectureStatusCode == 403
                            ? 'This runtime catalog is available to the Owner account only.'
                            : snapshot.architectureStatusCode == 401
                                ? 'Sign in with an authorized Research OS account to view this catalog.'
                                : 'The runtime catalog could not be loaded. Try again later.',
                      ),
                    )
                  : catalog.isEmpty
                      ? const ListTile(
                          leading: Icon(Icons.info_outline),
                          title: Text('No Skill metadata returned'),
                          subtitle: Text('The runtime did not provide a Skill catalog.'),
                        )
                      : Column(
                          children: catalog.map((skill) {
                            final name = (skill['name'] ?? 'Unnamed Skill').toString();
                            final domain = (skill['domain'] ?? 'general').toString();
                            final description = (skill['description'] ?? '').toString();
                            final protocolId = (skill['protocol_id'] ?? '').toString();
                            final protocolVersion = (skill['protocol_version'] ?? '').toString();
                            return ListTile(
                              key: ValueKey<String>('brain-skill-$name'),
                              leading: const Icon(Icons.auto_awesome_outlined),
                              title: Text(name),
                              subtitle: Text('$domain · $description'),
                              trailing: protocolId.isEmpty
                                  ? null
                                  : Text(
                                      '$protocolId\nv$protocolVersion',
                                      textAlign: TextAlign.end,
                                    ),
                            );
                          }).toList(),
                        ),
            ),
          ),
        ),
        const SizedBox(height: 20),
        EnterpriseSection(
          title: 'Friend runtime status',
          subtitle: 'Authenticated /owner/status metadata. Runtime identity, profile and session fields are intentionally not displayed.',
          child: Card(
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: SelectableText(
                'Brain profiles: ${profileCount ?? 'Unavailable'}\n\nProviders: ${providerCount ?? 'Unavailable'}\n\nSkill catalog entries: ${snapshot.architecture == null ? 'Unavailable' : catalog.length} (metadata only)',
              ),
            ),
          ),
        ),
      ],
    );
  }

  static int? _collectionCount(Map<String, dynamic> value, List<String> keys) {
    for (final key in keys) {
      final candidate = value[key];
      if (candidate is List) return candidate.length;
      if (candidate is Map) return candidate.length;
    }
    return null;
  }

  static List<Map<String, dynamic>> _skillCatalog(
    Map<String, dynamic>? architecture,
  ) {
    final raw = architecture?['skill_catalog'];
    if (raw is! List) return const <Map<String, dynamic>>[];
    return raw
        .whereType<Map>()
        .map((item) => Map<String, dynamic>.from(item))
        .toList();
  }
}

class _BrainSnapshot {
  const _BrainSnapshot({
    required this.architecture,
    required this.architectureError,
    required this.architectureStatusCode,
  });

  final Map<String, dynamic>? architecture;
  final String? architectureError;
  final int? architectureStatusCode;
}
