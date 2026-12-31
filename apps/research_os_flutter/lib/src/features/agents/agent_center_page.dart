import 'package:material_ui/material_ui.dart';

import '../../api/research_os_api_client.dart';
import '../../ui/enterprise_components.dart';

class AgentCenterPage extends StatefulWidget {
  const AgentCenterPage({required this.apiClient, super.key});
  final ResearchOSApiClient apiClient;

  @override
  State<AgentCenterPage> createState() => _AgentCenterPageState();
}

class _AgentCenterPageState extends State<AgentCenterPage> {
  bool _loading = true;
  bool _creating = false;
  bool _loadingHealth = false;
  bool _loadingWorkspaces = true;
  bool _searchingKnowledge = false;
  bool _permissionModeLoaded = false;
  bool _permissionGrantsAvailable = false;
  String _permissionModeState = 'unknown';
  String? _error;
  String? _workspace;
  List<Map<String, dynamic>> _runs = const [];
  List<Map<String, dynamic>> _agents = const [];
  List<Map<String, dynamic>> _workspaces = const [];
  List<Map<String, dynamic>> _knowledge = const [];
  final Map<String, Map<String, dynamic>> _permissionGrants = <String, Map<String, dynamic>>{};
  final Set<String> _busy = <String>{};
  final TextEditingController _knowledgeQuery = TextEditingController();

  @override
  void initState() {
    super.initState();
    _loadRuns();
    _loadWorkspaces();
  }

  @override
  void dispose() {
    _knowledgeQuery.dispose();
    super.dispose();
  }

  Future<void> _loadPermissionMode() async {
    try {
      final payload = await widget.apiClient.getAgentReadiness();
      final raw = payload['permission_grants'];
      final grants = raw is Map ? _map(raw) : <String, dynamic>{};
      final available = grants['available'] == true;
      if (mounted) {
        setState(() {
          _permissionModeLoaded = true;
          _permissionGrantsAvailable = available;
          _permissionModeState = '${grants['state'] ?? (available ? 'available' : 'unavailable_fail_closed')}';
        });
      }
    } catch (_) {
      if (mounted) {
        setState(() {
          _permissionModeLoaded = true;
          _permissionGrantsAvailable = false;
          _permissionModeState = 'unavailable_fail_closed';
        });
      }
    }
  }

  Future<void> _loadRuns() async {
    if (mounted) setState(() { _loading = true; _error = null; });
    await _loadPermissionMode();
    try {
      final payload = await widget.apiClient.getOrchestrations();
      final raw = payload['runs'];
      final runs = raw is List ? raw.whereType<Map>().map(_map).toList() : <Map<String, dynamic>>[];
      final grants = <String, Map<String, dynamic>>{};
      for (final run in runs) {
        final steps = run['steps'] is List ? run['steps'] as List : const [];
        for (final rawStep in steps.whereType<Map>()) {
          final step = _map(rawStep);
          final grantId = '${step['permission_grant_id'] ?? ''}'.trim();
          if (grantId.isEmpty || !_permissionGrantsAvailable) continue;
          try {
            final grantPayload = await widget.apiClient.getOrchestrationPermissionGrant(
              '${run['run_id'] ?? ''}',
              grantId,
            );
            if (grantPayload['grant'] is Map) {
              grants[grantId] = _map(grantPayload['grant'] as Map);
            }
          } on ResearchOSApiException catch (error) {
            if (error.statusCode == 403) {
              grants[grantId] = <String, dynamic>{'state': 'owner_only'};
            } else if (error.statusCode != 404) {
              rethrow;
            }
          }
        }
      }
      if (mounted) {
        setState(() {
          _runs = runs;
          _permissionGrants
            ..clear()
            ..addAll(grants);
          _loading = false;
        });
      }
    } catch (error) {
      if (mounted) setState(() { _loading = false; _error = error.toString(); });
    }
  }

  Future<void> _loadWorkspaces() async {
    setState(() => _loadingWorkspaces = true);
    try {
      final payload = await widget.apiClient.getV2Workspaces();
      final raw = payload['workspaces'];
      final items = raw is List ? raw.whereType<Map>().map(_map).toList() : <Map<String, dynamic>>[];
      final current = _workspace;
      final ids = items.map((item) => '${item['workspace_id'] ?? ''}').where((id) => id.isNotEmpty).toSet();
      if (!mounted) return;
      setState(() {
        _workspaces = items;
        _workspace = current != null && ids.contains(current)
            ? current
            : (ids.isEmpty ? null : ids.first);
        _loadingWorkspaces = false;
        _knowledge = const [];
      });
    } catch (error) {
      if (!mounted) return;
      setState(() {
        _loadingWorkspaces = false;
        _error = error.toString();
      });
    }
  }

  Future<void> _searchKnowledge() async {
    final workspace = _workspace;
    if (workspace == null) return;
    setState(() => _searchingKnowledge = true);
    try {
      final payload = await widget.apiClient.searchWorkspaceKnowledge(
        workspace,
        query: _knowledgeQuery.text,
      );
      final raw = payload['items'];
      final items = raw is List ? raw.whereType<Map>().map(_map).toList() : <Map<String, dynamic>>[];
      if (mounted) setState(() => _knowledge = items);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _searchingKnowledge = false);
    }
  }

  Future<void> _loadHealth() async {
    setState(() => _loadingHealth = true);
    try {
      final payload = await widget.apiClient.getAgents();
      final raw = payload['agents'];
      final agents = raw is List ? raw.whereType<Map>().map(_map).toList() : <Map<String, dynamic>>[];
      if (mounted) setState(() => _agents = agents);
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _loadingHealth = false);
    }
  }

  Future<void> _create() async {
    final draft = await showDialog<_Draft>(context: context, builder: (_) => const _CreateDialog());
    if (draft == null || !mounted) return;
    setState(() => _creating = true);
    try {
      await widget.apiClient.createOrchestration(objective: draft.objective, steps: draft.steps);
      await _loadRuns();
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    } finally {
      if (mounted) setState(() => _creating = false);
    }
  }

  Future<void> _requestStepPermission(
    String runId,
    String stepId,
  ) async {
    if (!mounted || runId.isEmpty || stepId.isEmpty || _busy.contains(runId)) return;
    setState(() { _busy.add(runId); _error = null; });
    try {
      await widget.apiClient.requestOrchestrationPermissionGrant(runId, stepId);
      await _loadRuns();
    } catch (error) {
      if (mounted) setState(() => _error = _describeActionError(error));
    } finally {
      if (mounted) setState(() => _busy.remove(runId));
    }
  }

  Future<void> _decideStepPermission(
    String runId,
    String grantId,
    Map<String, dynamic> run,
    Map<String, dynamic> step, {
    required bool approve,
  }) async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        key: const Key('step-permission-preview'),
        title: Text(approve ? 'Approve step permission?' : 'Deny step permission?'),
        content: SizedBox(
          width: 520,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text('Run: ${run['objective'] ?? 'Untitled workflow'}'),
              const SizedBox(height: 8),
              Text('Step: ${step['step_id'] ?? 'step'}'),
              Text('${step['objective'] ?? 'No objective'}'),
              const SizedBox(height: 8),
              Text('Attempt: ${step['attempt_count'] ?? 0} / ${step['max_attempts'] ?? 3}'),
              const SizedBox(height: 8),
              const Text(
                'This decision authorizes only the immutable request for this step and attempt. '
                'Approval does not execute the step; execution is a separate action.',
              ),
            ],
          ),
        ),
        actions: [
          TextButton(
            key: const Key('step-permission-decision-cancel'),
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Back'),
          ),
          FilledButton(
            key: const Key('step-permission-decision-submit'),
            onPressed: () => Navigator.pop(dialogContext, true),
            child: Text(approve ? 'Approve exact step' : 'Deny exact step'),
          ),
        ],
      ),
    );
    if (accepted != true || !mounted || _busy.contains(runId)) return;
    setState(() { _busy.add(runId); _error = null; });
    try {
      await widget.apiClient.decideOrchestrationPermissionGrant(
        runId,
        grantId,
        approve: approve,
        reason: approve ? 'Owner approved exact step request' : 'Owner denied exact step request',
      );
      await _loadRuns();
    } catch (error) {
      if (mounted) setState(() => _error = _describeActionError(error));
    } finally {
      if (mounted) setState(() => _busy.remove(runId));
    }
  }

  Future<void> _revokeStepPermission(String runId, String grantId) async {
    final accepted = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        title: const Text('Revoke unconsumed permission?'),
        content: const Text('Only pending or approved grants can be revoked. No executor action will be started.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(dialogContext, false), child: const Text('Back')),
          FilledButton(onPressed: () => Navigator.pop(dialogContext, true), child: const Text('Revoke grant')),
        ],
      ),
    );
    if (accepted != true || !mounted || _busy.contains(runId)) return;
    setState(() { _busy.add(runId); _error = null; });
    try {
      await widget.apiClient.revokeOrchestrationPermissionGrant(runId, grantId, reason: 'Owner revoked exact step grant');
      await _loadRuns();
    } catch (error) {
      if (mounted) setState(() => _error = _describeActionError(error));
    } finally {
      if (mounted) setState(() => _busy.remove(runId));
    }
  }

  bool _hasApprovedPermission(Map<String, dynamic> run) {
    final steps = run['steps'] is List ? run['steps'] as List : const [];
    return steps.whereType<Map>().any((raw) {
      final step = _map(raw);
      final grantId = '${step['permission_grant_id'] ?? ''}';
      return step['status'] == 'awaiting_permission' &&
          _permissionGrants[grantId]?['state'] == 'approved';
    });
  }

  List<Map<String, dynamic>> _permissionInboxItems() {
    final items = <Map<String, dynamic>>[];
    for (final run in _runs) {
      final steps = run['steps'] is List ? run['steps'] as List : const [];
      for (final raw in steps.whereType<Map>()) {
        final step = _map(raw);
        if (step['status'] == 'awaiting_permission') {
          items.add(<String, dynamic>{'run': run, 'step': step});
        }
      }
    }
    return items;
  }

  Future<void> _action(String id, String action) async {
    if (!mounted || id.isEmpty || _busy.contains(id)) return;
    if (!const {'execute', 'confirm', 'retry', 'cancel'}.contains(action)) {
      throw ArgumentError.value(action, 'action', 'Unsupported orchestration action');
    }
    setState(() {
      _busy.add(id);
      _error = null;
    });
    try {
      if (action == 'confirm') {
        await widget.apiClient.confirmOrchestration(id);
      } else if (action == 'retry') {
        await widget.apiClient.retryOrchestration(id);
      } else if (action == 'cancel') {
        await widget.apiClient.cancelOrchestration(id);
      } else if (action == 'execute') {
        await widget.apiClient.executeOrchestration(id);
      }
      await _loadRuns();
    } catch (error) {
      if (mounted) setState(() => _error = _describeActionError(error));
    } finally {
      if (mounted) setState(() => _busy.remove(id));
    }
  }

  String _describeActionError(Object error) {
    if (error is ResearchOSApiException) {
      if (error.statusCode == 400 && error.toString().contains('durable per-step permission grants are unavailable')) {
        return 'Per-step permission backend unavailable (fail-closed). Use the durable database backend.';
      }
      if (error.statusCode == 401) {
        return 'ต้องเข้าสู่ระบบใหม่ก่อนควบคุม Workflow (HTTP 401)';
      }
      if (error.statusCode == 403) {
        return 'บัญชีนี้ไม่มีสิทธิ์ Owner สำหรับควบคุม Workflow (HTTP 403)';
      }
    }
    return error.toString();
  }

  Future<void> _confirmWithPreview(Map<String, dynamic> run) async {
    final id = '${run['run_id'] ?? ''}';
    if (id.isEmpty || _busy.contains(id)) return;
    final steps = run['steps'] is List
        ? (run['steps'] as List).whereType<Map>().map(_map).toList()
        : <Map<String, dynamic>>[];
    final approved = await showDialog<bool>(
      context: context,
      builder: (dialogContext) => AlertDialog(
        key: const Key('orchestration-confirmation-preview'),
        title: const Text('Review workflow before confirmation'),
        content: SizedBox(
          width: 560,
          child: SingleChildScrollView(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              mainAxisSize: MainAxisSize.min,
              children: [
                const Text('Objective', style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 4),
                Text('${run['objective'] ?? 'Untitled orchestration'}', key: const Key('confirmation-preview-objective')),
                const SizedBox(height: 14),
                const Text('Steps to be confirmed', style: TextStyle(fontWeight: FontWeight.bold)),
                const SizedBox(height: 6),
                if (steps.isEmpty) const Text('No step details were returned by the API.'),
                for (final step in steps) ...[
                  ListTile(
                    contentPadding: EdgeInsets.zero,
                    title: Text('${step['step_id'] ?? 'step'}: ${step['objective'] ?? 'No objective'}'),
                    subtitle: Text(
                      'Agent: ${step['requested_agent'] ?? 'automatic'} • '
                      'Status: ${step['status'] ?? 'unknown'} • '
                      'Depends on: ${step['depends_on'] is List ? (step['depends_on'] as List).join(', ') : 'none'}',
                    ),
                  ),
                ],
                const SizedBox(height: 8),
                const Text(
                  'Confirmation authorizes the backend to continue the waiting workflow. '
                  'This preview shows the fields returned by the API; it does not independently verify external side effects or resource permissions. Review the objective and every step before proceeding.',
                ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(
            key: const Key('confirm-preview-cancel'),
            onPressed: () => Navigator.pop(dialogContext, false),
            child: const Text('Back'),
          ),
          FilledButton(
            key: const Key('confirm-preview-submit'),
            onPressed: () => Navigator.pop(dialogContext, true),
            child: const Text('Confirm workflow'),
          ),
        ],
      ),
    );
    if (approved == true && mounted) await _action(id, 'confirm');
  }

  bool _hasRetryableStep(List steps) => steps.whereType<Map>().any((raw) {
        final step = _map(raw);
        if (step['status'] != 'failed') return false;
        final attempts = int.tryParse('${step['attempt_count'] ?? 0}') ?? 0;
        final maxAttempts = int.tryParse('${step['max_attempts'] ?? 3}') ?? 3;
        return attempts < maxAttempts;
      });

  Future<void> _timeline(String id) async {
    try {
      final payload = await widget.apiClient.getOrchestrationTimeline(id);
      final raw = payload['events'];
      final events = raw is List ? raw.whereType<Map>().map(_map).toList() : <Map<String, dynamic>>[];
      if (!mounted) return;
      await showDialog<void>(
        context: context,
        builder: (context) => AlertDialog(
          title: Text('Run timeline • ${_short(id)}'),
          content: SizedBox(
            width: 600,
            child: events.isEmpty
                ? const Text('No timeline events yet.')
                : ListView.builder(
                    shrinkWrap: true,
                    itemCount: events.length,
                    itemBuilder: (_, i) => ListTile(
                      dense: true,
                      leading: const Icon(Icons.circle_outlined, size: 16),
                      title: Text('${events[i]['event_type'] ?? 'event'}'),
                      subtitle: Text('status: ${events[i]['run_status'] ?? 'unknown'} • step: ${events[i]['step_id'] ?? '-'}'),
                    ),
                  ),
          ),
          actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
        ),
      );
    } catch (error) {
      if (mounted) setState(() => _error = error.toString());
    }
  }

  @override
  Widget build(BuildContext context) {
    final approvals = _runs.where((run) => run['status'] == 'awaiting_confirmation').toList();
    final permissionItems = _permissionInboxItems();
    final compact = MediaQuery.sizeOf(context).width < 600;
    return ListView(
      padding: EdgeInsets.fromLTRB(compact ? 12 : 24, compact ? 12 : 22, compact ? 12 : 24, compact ? 16 : 32),
      children: [
        const EnterprisePageHeader(
          icon: Icons.smart_toy_outlined,
          title: 'Agent Center V2',
          subtitle: 'Orchestration graph, timeline, approvals, retry/cancel/continue, health และ workspace knowledge',
        ),
        const SizedBox(height: 18),
        EnterpriseSection(
          title: 'Workspace & knowledge',
          subtitle: 'เลือก workspace จริงจาก local index และค้นหา records พร้อม provenance',
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              const Icon(Icons.workspaces_outline),
              const SizedBox(width: 12),
              Expanded(
                child: DropdownButton<String>(
                  key: const Key('workspace-selector'),
                  value: _workspace,
                  isExpanded: true,
                  hint: Text(_loadingWorkspaces ? 'Loading workspaces...' : 'No workspace indexed'),
                  items: _workspaces.map((item) {
                    final id = '${item['workspace_id'] ?? ''}';
                    return DropdownMenuItem(value: id, child: Text('${item['name'] ?? id}'));
                  }).where((item) => item.value?.isNotEmpty == true).toList(),
                  onChanged: _loadingWorkspaces ? null : (value) => setState(() { _workspace = value; _knowledge = const []; }),
                ),
              ),
              IconButton(
                key: const Key('refresh-workspaces'),
                tooltip: 'Refresh workspaces',
                onPressed: _loadingWorkspaces ? null : _loadWorkspaces,
                icon: const Icon(Icons.refresh),
              ),
            ]),
            const SizedBox(height: 10),
            if (compact) ...<Widget>[
              TextField(
                key: const Key('knowledge-search-query'),
                controller: _knowledgeQuery,
                enabled: _workspace != null,
                decoration: const InputDecoration(
                  prefixIcon: Icon(Icons.search),
                  labelText: 'Search workspace knowledge',
                ),
                onSubmitted: (_) => _searchKnowledge(),
              ),
              const SizedBox(height: 8),
              Align(
                alignment: Alignment.centerRight,
                child: Semantics(
                  button: true,
                  label: 'Search workspace knowledge',
                  child: FilledButton.icon(
                    key: const Key('knowledge-search-button'),
                    onPressed: _workspace == null || _searchingKnowledge ? null : _searchKnowledge,
                    icon: const Icon(Icons.manage_search),
                    label: const Text('Search'),
                  ),
                ),
              ),
            ] else
              Row(children: [
                Expanded(
                  child: TextField(
                    key: const Key('knowledge-search-query'),
                    controller: _knowledgeQuery,
                    enabled: _workspace != null,
                    decoration: const InputDecoration(
                      prefixIcon: Icon(Icons.search),
                      labelText: 'Search workspace knowledge',
                    ),
                    onSubmitted: (_) => _searchKnowledge(),
                  ),
                ),
                const SizedBox(width: 10),
                Semantics(
                  button: true,
                  label: 'Search workspace knowledge',
                  child: FilledButton.icon(
                    key: const Key('knowledge-search-button'),
                    onPressed: _workspace == null || _searchingKnowledge ? null : _searchKnowledge,
                    icon: const Icon(Icons.manage_search),
                    label: const Text('Search'),
                  ),
                ),
              ]),
            if (_searchingKnowledge) const LinearProgressIndicator(),
            if (_knowledge.isNotEmpty) ...[
              const SizedBox(height: 10),
              ..._knowledge.map((record) {
                final provenance = record['provenance'] is Map ? _map(record['provenance'] as Map) : <String, dynamic>{};
                return Card(
                  child: ListTile(
                    leading: const Icon(Icons.fact_check_outlined),
                    title: Text('${record['title'] ?? record['record_id'] ?? 'Knowledge record'}'),
                    subtitle: Text('${record['kind'] ?? 'record'} • source: ${provenance['source_type'] ?? 'unknown'} / ${provenance['source_id'] ?? '-'}'),
                    trailing: Text('score ${record['score'] ?? 0}'),
                  ),
                );
              }),
            ],
          ]),
        ),
        const SizedBox(height: 18),
        EnterpriseSection(
          title: 'Approval inbox',
          subtitle: 'Write-capable actions ต้องยืนยันก่อน execute',
          child: approvals.isEmpty
              ? const ListTile(leading: Icon(Icons.verified_outlined), title: Text('No approvals waiting'))
              : Column(children: approvals.map((run) {
                  final id = '${run['run_id'] ?? ''}';
                  return ListTile(
                    key: Key('approval-$id'),
                    leading: const Icon(Icons.approval_outlined),
                    title: Text('${run['objective'] ?? 'Approval required'}'),
                    trailing: Semantics(
                      button: true,
                      label: 'Approve orchestration ${_short(id)}',
                      child: FilledButton(
                        key: Key('approval-confirm-$id'),
                        onPressed: _busy.contains(id) ? null : () => _confirmWithPreview(run),
                        child: const Text('Approve'),
                      ),
                    ),
                  );
                }).toList()),
        ),
        const SizedBox(height: 18),
        EnterpriseSection(
          title: 'Per-step permission inbox',
          subtitle: 'Owner approval is bound to one immutable step and attempt; approval never executes the step.',
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              if (_permissionModeLoaded && !_permissionGrantsAvailable)
                Card(
                  key: const Key('permission-grants-unavailable'),
                  child: ListTile(
                    leading: const Icon(Icons.block),
                    title: const Text('Per-step permission backend unavailable (fail-closed)'),
                    subtitle: Text(
                      'Backend mode: $_permissionModeState. Legacy JSON orchestration is not used for grants. '
                      'Configure a durable database orchestration backend and permission store before approving steps.',
                    ),
                  ),
                ),
              permissionItems.isEmpty
              ? const ListTile(
                  leading: Icon(Icons.verified_user_outlined),
                  title: Text('No per-step permission requests waiting'),
                )
              : Column(
                  children: permissionItems.map((item) {
                    final run = item['run'] as Map<String, dynamic>;
                    final step = item['step'] as Map<String, dynamic>;
                    final runId = '${run['run_id'] ?? ''}';
                    final stepId = '${step['step_id'] ?? ''}';
                    final grantId = '${step['permission_grant_id'] ?? ''}';
                    final grant = grantId.isEmpty ? null : _permissionGrants[grantId];
                    final state = grant?['state']?.toString() ?? (grantId.isEmpty ? 'not_requested' : 'unavailable');
                    final busy = _busy.contains(runId) || !_permissionGrantsAvailable;
                    final grantsUnavailable = _permissionModeLoaded && !_permissionGrantsAvailable;
                    return Card(
                      key: Key('step-permission-$runId-$stepId'),
                      child: Padding(
                        padding: const EdgeInsets.all(12),
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('${run['objective'] ?? 'Workflow'}', style: const TextStyle(fontWeight: FontWeight.bold)),
                            const SizedBox(height: 4),
                            Text('$stepId • ${step['objective'] ?? 'No objective'}'),
                            Text('Agent: ${step['requested_agent'] ?? 'automatic'} • Attempt ${step['attempt_count'] ?? 0} / ${step['max_attempts'] ?? 3}'),
                            Text('Grant: $state • ${grant?['risk_class'] ?? 'risk classification pending'}'),
                            if (grant != null && grant['executor_id'] is String && grant['operation'] is String)
                              Text('Executor: ${grant['executor_id']} • Operation: ${grant['operation']}'),
                            if (grant != null && grant['request_fingerprint'] is String)
                              SelectableText('Request fingerprint: ${grant['request_fingerprint']}'),
                            if (grantsUnavailable)
                              const Text('Grant mutations are disabled while the durable permission backend is unavailable.'),
                            if (state == 'owner_only')
                              const Text('Owner-only permission is required to inspect this grant.'),
                            const SizedBox(height: 8),
                            Wrap(
                              spacing: 8,
                              runSpacing: 8,
                              children: [
                                if (grantId.isEmpty || const {'denied', 'expired', 'revoked', 'unavailable'}.contains(state))
                                  OutlinedButton(
                                    key: Key('permission-request-$runId-$stepId'),
                                    onPressed: busy ? null : () => _requestStepPermission(runId, stepId),
                                    child: const Text('Request permission'),
                                  ),
                                if (state == 'pending') ...[
                                  FilledButton(
                                    key: Key('permission-approve-$runId-$stepId'),
                                    onPressed: busy ? null : () => _decideStepPermission(runId, grantId, run, step, approve: true),
                                    child: const Text('Approve exact step'),
                                  ),
                                  OutlinedButton(
                                    key: Key('permission-deny-$runId-$stepId'),
                                    onPressed: busy ? null : () => _decideStepPermission(runId, grantId, run, step, approve: false),
                                    child: const Text('Deny'),
                                  ),
                                  TextButton(
                                    key: Key('permission-revoke-$runId-$stepId'),
                                    onPressed: busy ? null : () => _revokeStepPermission(runId, grantId),
                                    child: const Text('Revoke'),
                                  ),
                                ],
                                if (state == 'approved') ...[
                                  const Chip(label: Text('Approved • execution separate')),
                                  TextButton(
                                    key: Key('permission-revoke-$runId-$stepId'),
                                    onPressed: busy ? null : () => _revokeStepPermission(runId, grantId),
                                    child: const Text('Revoke'),
                                  ),
                                ],
                                if (state == 'consumed')
                                  const Chip(label: Text('Consumed once • no replay')),
                                if (state == 'unavailable')
                                  const Text('Grant state unavailable. Refresh or check backend configuration.'),
                              ],
                            ),
                          ],
                        ),
                      ),
                    );
                  }).toList(),
                ),
            ],
          ),
        ),
        const SizedBox(height: 18),
        EnterpriseSection(
          title: 'Multi-Agent orchestration',
          subtitle: 'Visual dependency graph, status และ run controls',
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (compact) ...<Widget>[
              Text(_loading ? 'กำลังโหลด orchestration...' : '${_runs.length} orchestration run(s)'),
              const SizedBox(height: 8),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                alignment: WrapAlignment.start,
                children: <Widget>[
                  Semantics(
                    button: true,
                    label: 'Create orchestration',
                    child: FilledButton.icon(
                      key: const Key('create-orchestration-button'),
                      onPressed: _creating ? null : _create,
                      icon: const Icon(Icons.add),
                      label: const Text('Create orchestration'),
                    ),
                  ),
                  IconButton(
                    onPressed: _loading ? null : _loadRuns,
                    icon: const Icon(Icons.refresh),
                  ),
                ],
              ),
            ] else
              Row(children: [
                Expanded(child: Text(_loading ? 'กำลังโหลด orchestration...' : '${_runs.length} orchestration run(s)')),
                Semantics(
                  button: true,
                  label: 'Create orchestration',
                  child: FilledButton.icon(
                    key: const Key('create-orchestration-button'),
                    onPressed: _creating ? null : _create,
                    icon: const Icon(Icons.add),
                    label: const Text('Create orchestration'),
                  ),
                ),
                IconButton(onPressed: _loading ? null : _loadRuns, icon: const Icon(Icons.refresh)),
              ]),
            if (_loading) const LinearProgressIndicator(),
            if (_error != null) ListTile(leading: const Icon(Icons.error_outline), title: const Text('Agent Center API warning'), subtitle: Text(_error!)),
            if (!_loading && _runs.isEmpty)
              const Card(child: ListTile(
                leading: Icon(Icons.hub_outlined),
                title: Text('No orchestration runs yet'),
                subtitle: Text('กด Create orchestration เพื่อสร้างแผนงาน Multi-Agent ใหม่จากหน้านี้'),
              )),
            ..._runs.map(_runCard),
          ]),
        ),
        const SizedBox(height: 18),
        EnterpriseSection(
          title: 'Agent health & capabilities',
          subtitle: 'Core agents และ V2 Completion Crew',
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Align(
              alignment: Alignment.centerRight,
              child: OutlinedButton.icon(
                key: const Key('load-agent-health'),
                onPressed: _loadingHealth ? null : _loadHealth,
                icon: const Icon(Icons.monitor_heart_outlined),
                label: const Text('Refresh health'),
              ),
            ),
            if (_loadingHealth) const LinearProgressIndicator(),
            if (_agents.isEmpty && !_loadingHealth) const ListTile(title: Text('Health data not loaded')),
            ..._agents.map((agent) {
              final health = agent['health'] is Map ? _map(agent['health'] as Map) : <String, dynamic>{};
              return ListTile(
                leading: Icon(health['ready'] == true ? Icons.check_circle_outline : Icons.error_outline),
                title: Text('${agent['name'] ?? agent['agent_id'] ?? 'Agent'}'),
                subtitle: Text('${agent['permission_profile'] ?? 'standard'}'),
                trailing: Chip(label: Text('${health['status'] ?? 'unknown'}')),
              );
            }),
          ]),
        ),
      ],
    );
  }

  Widget _runCard(Map<String, dynamic> run) {
    final id = '${run['run_id'] ?? ''}';
    final status = '${run['status'] ?? 'unknown'}';
    final steps = run['steps'] is List ? run['steps'] as List : const [];
    final busy = _busy.contains(id);
    return Card(
      margin: const EdgeInsets.only(top: 10),
      child: Padding(
        padding: const EdgeInsets.all(14),
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [Expanded(child: Text('${run['objective'] ?? 'Untitled orchestration'}')), Chip(label: Text(status))]),
          Text('Run ${_short(id)}'),
          const SizedBox(height: 10),
          Semantics(
            label: 'Orchestration dependency graph for run ${_short(id)}',
            child: _DependencyGraph(steps: steps.whereType<Map>().map(_map).toList()),
          ),
          const SizedBox(height: 8),
          Wrap(spacing: 8, runSpacing: 8, children: [
            OutlinedButton.icon(
              key: Key('timeline-$id'),
              onPressed: busy ? null : () => _timeline(id),
              icon: const Icon(Icons.timeline),
              label: const Text('Timeline'),
            ),
            if (status == 'awaiting_permission' && _hasApprovedPermission(run))
              OutlinedButton.icon(
                key: Key('execute-approved-$id'),
                onPressed: busy ? null : () => _action(id, 'execute'),
                icon: const Icon(Icons.play_arrow),
                label: const Text('Execute approved step'),
              ),
            if (status == 'planned')
              Semantics(
                button: true,
                label: 'Execute orchestration ${_short(id)}',
                child: OutlinedButton.icon(
                  key: Key('execute-$id'),
                  onPressed: busy ? null : () => _action(id, 'execute'),
                  icon: const Icon(Icons.play_arrow),
                  label: const Text('Execute'),
                ),
              ),
            if ((status == 'interrupted' || status == 'blocked') && steps.isNotEmpty)
              OutlinedButton.icon(
                key: Key('continue-$id'),
                onPressed: busy ? null : () => _action(id, 'execute'),
                icon: const Icon(Icons.play_circle_outline),
                label: const Text('Continue'),
              ),
            if (status == 'failed' && _hasRetryableStep(steps))
              OutlinedButton(
                key: Key('retry-$id'),
                onPressed: busy ? null : () => _action(id, 'retry'),
                child: const Text('Retry'),
              ),
            if (const {'planned', 'interrupted', 'blocked', 'awaiting_confirmation', 'awaiting_permission'}.contains(status))
              TextButton(
                key: Key('cancel-$id'),
                onPressed: busy ? null : () => _action(id, 'cancel'),
                child: const Text('Cancel'),
              ),
            if (status == 'awaiting_confirmation')
              FilledButton(
                key: Key('confirm-$id'),
                onPressed: busy ? null : () => _confirmWithPreview(run),
                child: const Text('Review & confirm'),
              ),
          ]),
        ]),
      ),
    );
  }

  static Map<String, dynamic> _map(Map<dynamic, dynamic> value) => value.map((key, value) => MapEntry(key.toString(), value));
  static String _short(String value) => value.length <= 8 ? value : value.substring(0, 8);
}

class _DependencyGraph extends StatelessWidget {
  const _DependencyGraph({required this.steps});
  final List<Map<String, dynamic>> steps;

  @override
  Widget build(BuildContext context) {
    if (steps.isEmpty) return const Text('No steps');
    return Wrap(
      key: const Key('orchestration-dependency-graph'),
      crossAxisAlignment: WrapCrossAlignment.center,
      spacing: 8,
      runSpacing: 8,
      children: [
        for (var index = 0; index < steps.length; index++) ...[
          if (index > 0) const Icon(Icons.arrow_forward, size: 18),
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
            decoration: BoxDecoration(
              border: Border.all(color: Theme.of(context).dividerColor),
              borderRadius: BorderRadius.circular(10),
            ),
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
              Text('${steps[index]['step_id'] ?? 'step'} • ${steps[index]['requested_agent'] ?? 'auto'}'),
              Text('${steps[index]['status'] ?? 'planned'}', style: Theme.of(context).textTheme.labelSmall),
              if (steps[index]['depends_on'] is List && (steps[index]['depends_on'] as List).isNotEmpty)
                Text('← ${(steps[index]['depends_on'] as List).join(', ')}', style: Theme.of(context).textTheme.bodySmall),
            ]),
          ),
        ],
      ],
    );
  }
}

class _CreateDialog extends StatefulWidget {
  const _CreateDialog();
  @override
  State<_CreateDialog> createState() => _CreateDialogState();
}

class _CreateDialogState extends State<_CreateDialog> {
  final objective = TextEditingController();
  final first = TextEditingController();
  final second = TextEditingController();
  String firstAgent = 'research';
  String secondAgent = 'document';
  static const agents = [
    'research', 'developer', 'document', 'github', 'google_workspace', 'shift',
    'v2_workspace_engineer', 'v2_agent_center_engineer', 'v2_api_compat_engineer', 'v2_reliability_release_engineer',
  ];

  @override
  void dispose() { objective.dispose(); first.dispose(); second.dispose(); super.dispose(); }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: const Text('Create orchestration'),
    content: SizedBox(width: 560, child: Column(mainAxisSize: MainAxisSize.min, children: [
      TextField(key: const Key('orchestration-objective'), controller: objective, decoration: const InputDecoration(labelText: 'Objective')),
      const SizedBox(height: 10),
      _step(first, const Key('orchestration-step-1'), firstAgent, (v) => setState(() => firstAgent = v ?? 'research')),
      const SizedBox(height: 10),
      _step(second, const Key('orchestration-step-2'), secondAgent, (v) => setState(() => secondAgent = v ?? 'document')),
    ])),
    actions: [
      TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
      FilledButton(key: const Key('submit-orchestration'), onPressed: _submit, child: const Text('Create')),
    ],
  );

  Widget _step(TextEditingController c, Key key, String value, ValueChanged<String?> changed) => Row(children: [
    Expanded(child: TextField(key: key, controller: c, decoration: const InputDecoration(labelText: 'Step objective'))),
    const SizedBox(width: 10),
    DropdownButton<String>(value: value, items: agents.map((id) => DropdownMenuItem(value: id, child: Text(id))).toList(), onChanged: changed),
  ]);

  void _submit() {
    final o = objective.text.trim();
    final a = first.text.trim();
    final b = second.text.trim();
    if (o.isEmpty || a.isEmpty || b.isEmpty) return;
    Navigator.pop(context, _Draft(o, [
      {'step_id': 'step-1', 'objective': a, 'requested_agent': firstAgent},
      {'step_id': 'step-2', 'objective': b, 'requested_agent': secondAgent, 'depends_on': <String>['step-1']},
    ]));
  }
}

class _Draft {
  const _Draft(this.objective, this.steps);
  final String objective;
  final List<Map<String, Object?>> steps;
}
