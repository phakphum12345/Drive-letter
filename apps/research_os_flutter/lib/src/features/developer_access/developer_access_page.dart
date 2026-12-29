import 'package:material_ui/material_ui.dart';

import '../../api/developer_access_api_client.dart';
import '../../api/research_os_api_client.dart';
import 'flutter_code_tool_page.dart';

class DeveloperAccessPage extends StatefulWidget {
  DeveloperAccessPage({
    DeveloperAccessApiClient? client,
    ResearchOSApiClient? apiClient,
    super.key,
  }) : client = client ??
            DeveloperAccessApiClient(
              baseUrl: apiClient?.baseUrl,
              sessionTokenProvider: () => apiClient?.sessionToken,
            );

  final DeveloperAccessApiClient client;

  @override
  State<DeveloperAccessPage> createState() => _DeveloperAccessPageState();
}

class _DeveloperAccessPageState extends State<DeveloperAccessPage> {
  bool _loading = true;
  bool _signedIn = false;
  String? _principal;
  String? _error;
  List<Map<String, dynamic>> _requests = const [];
  List<Map<String, dynamic>> _grants = const [];

  // GitHub UX/UI state
  int _tab = 3; // Agents
  String _branch = 'main';
  String _repo = 'phakphum12345/Drive-letter';
  List<String> _repos = const ['phakphum12345/Drive-letter'];
  List<Map<String, dynamic>> _ghItems = const [];
  String _ghPath = '';
  String _ghContent = '';
  String _ghFile = '';
  List<Map<String, dynamic>> _localItems = const [];
  String _localPath = '';
  String _localParent = '';
  String _localFile = '';
  String _localContent = '';
  String _source = 'local';
  String _model = 'qwen2.5-coder:3b';
  String _agentStatus = 'Ready';
  bool _pinned = false, _watched = false, _starred = false;
  String? _agentDiff;
  final _search = TextEditingController();
  final _prompt = TextEditingController(
      text: 'เพิ่มหน้า Developer Access แบบ GitHub');
  final _logs = <String>[
    '\$ agent run --model qwen2.5-coder:3b --project research_os_flutter',
    '→ อ่าน README.md',
    '→ กำลังแก้โค้ด...',
    '✓ แก้เสร็จ รอตรวจ Diff',
    '\$ flutter analyze',
    '✓ No issues found',
  ];

  @override
  void initState() {
    super.initState();
    _refresh();
    _loadRepos();
    _loadLocal('');
  }

  @override
  void dispose() {
    _search.dispose();
    _prompt.dispose();
    super.dispose();
  }



  Future<void> _loadLocal(String path) async {
    try {
      final payload = await widget.client.listLocal(path: path);
      final raw = payload['items'];
      if (mounted) {
        setState(() {
          _localPath = payload['path']?.toString() ?? '';
          _localParent = payload['parent']?.toString() ?? '';
          _localItems = raw is List
              ? raw.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
              : const [];
        });
      }
    } catch (e) {
      if (mounted) setState(() => _logs.add('Local list error: $e'));
    }
  }

  Future<void> _openLocal(Map<String, dynamic> item) async {
    final path = item['path'].toString();
    if (item['type'] == 'dir') return _loadLocal(path);
    try {
      final payload = await widget.client.readLocal(path);
      if (mounted) {
        setState(() {
          _localFile = path;
          _localContent = payload['content']?.toString() ?? '';
          _logs.add('opened local $path');
        });
      }
    } catch (e) {
      if (mounted) setState(() => _logs.add('Local file error: $e'));
    }
  }

  Future<void> _loadRepos() async {
    try {
      final payload = await widget.client.getGithubRepos();
      final raw = payload['repositories'];
      if (raw is List && mounted) {
        setState(() => _repos = raw.whereType<Map>()
            .map((e) => e['full_name'].toString()).toList());
      }
      await _loadGh('');
    } catch (e) {
      if (mounted) setState(() => _logs.add('Github repos error: $e'));
    }
  }

  Future<void> _loadGh(String path) async {
    try {
      final payload = await widget.client.getGithubContents(_repo, path: path);
      final raw = payload['items'];
      if (mounted) {
        setState(() {
          _ghPath = path;
          _ghItems = raw is List
              ? raw.whereType<Map>().map((e) => Map<String, dynamic>.from(e)).toList()
              : const [];
        });
      }
    } catch (e) {
      if (mounted) setState(() => _logs.add('Github contents error: $e'));
    }
  }

  Future<void> _openGh(Map<String, dynamic> item) async {
    final path = item['path'].toString();
    if (item['type'] == 'dir') return _loadGh(path);
    try {
      final payload = await widget.client.readGithubFile(_repo, path);
      if (mounted) {
        setState(() {
          _ghFile = path;
          _ghContent = payload['content']?.toString() ?? '';
          _logs.add('opened $_repo/$path');
        });
      }
    } catch (e) {
      if (mounted) setState(() => _logs.add('Github file error: $e'));
    }
  }

  Future<void> _refresh() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final session = await widget.client.getSession();
      final results =
          await Future.wait<Map<String, dynamic>>(<Future<Map<String, dynamic>>>[
        widget.client.getOwnerRequests(status: 'pending'),
        widget.client.getOwnerGrants(),
      ]);
      if (!mounted) return;
      setState(() {
        _signedIn = session['authenticated'] == true;
        _principal = session['principal']?.toString();
        _requests = _items(results[0]);
        _grants = _items(results[1]);
        _loading = false;
      });
    } on DeveloperAccessApiException catch (error) {
      if (!mounted) return;
      setState(() {
        _signedIn = false;
        _principal = null;
        _requests = const [];
        _grants = const [];
        _error = error.message;
        _loading = false;
      });
    }
  }

  static List<Map<String, dynamic>> _items(Map<String, dynamic> payload) {
    final raw = payload['items'];
    if (raw is! List) return const [];
    return raw
        .whereType<Map>()
        .map((item) => Map<String, dynamic>.from(item))
        .toList();
  }

  List<String> _requestedScopes(Map<String, dynamic> request) {
    final raw = request['requested_scopes'];
    if (raw is! List) return const <String>['read'];
    return raw
        .map((value) => value.toString())
        .where((value) => value.isNotEmpty)
        .toList();
  }

  void _snack(String s) =>
      ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(s)));

  Future<void> _approve(Map<String, dynamic> request,
      {required bool readOnly}) async {
    final requestId = request['request_id']?.toString() ?? '';
    if (requestId.isEmpty) return;
    final scopes = readOnly ? const <String>['read'] : _requestedScopes(request);
    try {
      await widget.client
          .approveRequest(requestId, scopes: scopes, expiresInSeconds: 3600);
      if (!mounted) return;
      _snack(readOnly ? 'อนุมัติ Read-only 1 ชั่วโมงแล้ว' : 'อนุมัติตาม Scope ที่ขอ 1 ชั่วโมงแล้ว');
      await _refresh();
    } on DeveloperAccessApiException catch (error) {
      if (!mounted) return;
      _snack(error.message);
    }
  }

  Future<void> _reject(Map<String, dynamic> request) async {
    final requestId = request['request_id']?.toString() ?? '';
    if (requestId.isEmpty) return;
    try {
      await widget.client
          .rejectRequest(requestId, reason: 'Rejected by resource owner');
      if (!mounted) return;
      _snack('ปฏิเสธคำขอแล้ว');
      await _refresh();
    } on DeveloperAccessApiException catch (error) {
      if (!mounted) return;
      _snack(error.message);
    }
  }

  Future<void> _revoke(Map<String, dynamic> grant) async {
    final grantId = grant['grant_id']?.toString() ?? '';
    if (grantId.isEmpty) return;
    try {
      await widget.client
          .revokeGrant(grantId, reason: 'Revoked by resource owner');
      if (!mounted) return;
      _snack('เพิกถอนสิทธิ์แล้ว');
      await _refresh();
    } on DeveloperAccessApiException catch (error) {
      if (!mounted) return;
      _snack(error.message);
    }
  }

  Future<void> _runAgent() async {
    if (_prompt.text.trim().isEmpty) return;
    setState(() {
      _agentStatus = 'Running';
      _agentDiff = null;
      _logs.addAll([
        '\$ agent run --model $_model --project research_os_flutter',
        '→ ${_prompt.text.trim()}',
        '→ กำลังแก้โค้ด...',
      ]);
    });
    await Future.delayed(const Duration(seconds: 1));
    if (!mounted) return;
    setState(() {
      _agentStatus = 'Ready';
      _logs.addAll(['✓ แก้เสร็จ รอตรวจ Diff', '\$ flutter analyze', '✓ No issues found']);
      _agentDiff = '- // โค้ดเดิม\n+ // Agent: ${_prompt.text.trim()}';
    });
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      key: const Key('developer-access-page'),
      backgroundColor: Colors.white,
      body: _loading
          ? const Center(child: CircularProgressIndicator())
          : !_signedIn
              ? _SignedOutState(
                  error: _error, baseUrl: widget.client.baseUrl, onRetry: _refresh)
              : Column(children: [
                  _topBar(),
                  _tabs(),
                  Expanded(
                    child: RefreshIndicator(
                      onRefresh: _refresh,
                      child: ListView(
                        key: const Key('developer-access-scroll'),
                        padding: const EdgeInsets.fromLTRB(24, 18, 24, 24),
                        children: [
                          Center(
                            child: ConstrainedBox(
                              constraints: const BoxConstraints(maxWidth: 1280),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  _repoHeader(),
                                  const SizedBox(height: 20),
                                  LayoutBuilder(builder: (_, c) {
                                    final left = _left();
                                    final right = _right();
                                    return c.maxWidth < 900
                                        ? Column(children: [
                                            left,
                                            const SizedBox(height: 24),
                                            right
                                          ])
                                        : Row(
                                            crossAxisAlignment:
                                                CrossAxisAlignment.start,
                                            children: [
                                              Expanded(flex: 7, child: left),
                                              const SizedBox(width: 32),
                                              SizedBox(width: 300, child: right),
                                            ],
                                          );
                                  }),
                                  const SizedBox(height: 28),
                                  Text('คำขอที่รออนุมัติ (${_requests.length})',
                                      style: Theme.of(context).textTheme.titleLarge),
                                  const SizedBox(height: 10),
                                  if (_requests.isEmpty)
                                    const _EmptyCard(
                                        message: 'ไม่มีคำขอ Developer ที่รอการอนุมัติ')
                                  else
                                    ..._requests.map((request) => _RequestCard(
                                          request: request,
                                          onApprove: () =>
                                              _approve(request, readOnly: false),
                                          onApproveReadOnly: () =>
                                              _approve(request, readOnly: true),
                                          onReject: () => _reject(request),
                                        )),
                                  const SizedBox(height: 22),
                                  Text('สิทธิ์ที่กำลังใช้งาน (${_grants.length})',
                                      style: Theme.of(context).textTheme.titleLarge),
                                  const SizedBox(height: 10),
                                  if (_grants.isEmpty)
                                    const _EmptyCard(
                                        message: 'ไม่มี Developer grant ที่ active')
                                  else
                                    ..._grants.map((grant) => _GrantCard(
                                        grant: grant,
                                        onRevoke: () => _revoke(grant))),
                                ],
                              ),
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  _statusBar(),
                ]),
    );
  }

  Widget _iconBtn(IconData i, String tip, VoidCallback f) =>
      IconButton(tooltip: tip, onPressed: f, icon: Icon(i, size: 20));

  Widget _topBar() => Container(
        height: 56,
        padding: const EdgeInsets.symmetric(horizontal: 16),
        decoration: const BoxDecoration(
            border: Border(bottom: BorderSide(color: Color(0xFFD1D9E0)))),
        child: Row(children: [
          const CircleAvatar(
              radius: 16,
              backgroundColor: Colors.black,
              child: Icon(Icons.code, color: Colors.white, size: 18)),
          const SizedBox(width: 12),
          PopupMenuButton<String>(
            tooltip: 'Select repository',
            initialValue: _repo,
            onSelected: (v) {
              setState(() { _repo = v; _ghContent = ''; _ghFile = ''; });
              _loadGh('');
            },
            itemBuilder: (_) => _repos
                .map((r) => PopupMenuItem(value: r, child: Text(r)))
                .toList(),
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              ConstrainedBox(constraints: const BoxConstraints(maxWidth: 150), child: Text(_repo, overflow: TextOverflow.ellipsis, style: const TextStyle(fontWeight: FontWeight.bold))),
              const Icon(Icons.arrow_drop_down),
            ]),
          ),
          const SizedBox(width: 12),
          Expanded(child: Align(alignment: Alignment.centerRight, child: ConstrainedBox(constraints: const BoxConstraints(maxWidth: 230), child: SizedBox(
            width: 230,
            child: TextField(
              controller: _search,
              onChanged: (_) => setState(() {}),
              decoration: InputDecoration(
                  hintText: 'Type / to search',
                  isDense: true,
                  prefixIcon: const Icon(Icons.search, size: 18),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(6))),
            ),
          )))),
          _iconBtn(Icons.terminal, 'Terminal',
              () => setState(() { _tab = 3; _logs.add('\$ terminal opened'); })),
          _iconBtn(Icons.smart_toy_outlined, 'Agent',
              () => setState(() => _tab = 3)),
          PopupMenuButton<String>(
            tooltip: 'New',
            onSelected: (v) => _snack('New $v'),
            itemBuilder: (_) => ['file', 'issue', 'pull request', 'codespace']
                .map((e) => PopupMenuItem(value: e, child: Text('New $e')))
                .toList(),
            child: const Padding(
                padding: EdgeInsets.all(8), child: Text('+  ▾')),
          ),
          _iconBtn(Icons.radio_button_unchecked, 'Issues',
              () => setState(() => _tab = 1)),
          _iconBtn(Icons.call_split, 'Pull requests',
              () => setState(() => _tab = 2)),
          _iconBtn(Icons.grid_view, 'Codespaces',
              () => setState(() => _tab = 3)),
          _iconBtn(Icons.inbox_outlined, 'Inbox', _refresh),
          IconButton(
            key: const Key('developer-access-refresh'),
            tooltip: 'Refresh',
            onPressed: _loading ? null : _refresh,
            icon: const Icon(Icons.refresh, size: 20),
          ),
          const CircleAvatar(
              radius: 16,
              backgroundColor: Color(0xFF8250DF),
              child: Text('P', style: TextStyle(color: Colors.white))),
        ]),
      );

  Widget _tabs() {
    final tabs = <(String, IconData, String?)>[
      ('Code', Icons.code, null),
      ('Issues', Icons.radio_button_unchecked, '${_requests.length}'),
      ('Pull requests', Icons.call_split, '${_grants.length}'),
      ('Agents', Icons.smart_toy_outlined, null),
      ('Discussions', Icons.forum_outlined, null),
      ('Actions', Icons.play_circle_outline, null),
    ];
    return Container(
      decoration: const BoxDecoration(
          border: Border(bottom: BorderSide(color: Color(0xFFD1D9E0)))),
      child: Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
        for (var i = 0; i < tabs.length; i++)
          InkWell(
            onTap: () => setState(() => _tab = i),
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
              decoration: BoxDecoration(
                  border: Border(
                      bottom: BorderSide(
                          width: 2,
                          color: _tab == i
                              ? const Color(0xFFFD8C73)
                              : Colors.transparent))),
              child: Row(children: [
                Icon(tabs[i].$2, size: 17),
                const SizedBox(width: 6),
                Text(tabs[i].$1,
                    style: TextStyle(
                        fontWeight: _tab == i ? FontWeight.w600 : null)),
                if (tabs[i].$3 != null) ...[
                  const SizedBox(width: 6),
                  Chip(
                      label: Text(tabs[i].$3!),
                      visualDensity: VisualDensity.compact),
                ],
              ]),
            ),
          ),
        PopupMenuButton<String>(
          onSelected: _snack,
          itemBuilder: (_) =>
              ['Projects', 'Wiki', 'Security', 'Insights', 'Settings']
                  .map((e) => PopupMenuItem(value: e, child: Text(e)))
                  .toList(),
          child: const Padding(
              padding: EdgeInsets.all(10), child: Text('More ▾')),
        ),
      ]),
    );
  }

  Widget _repoHeader() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
          const Icon(Icons.grid_view, color: Color(0xFF8250DF)),
          const SizedBox(width: 8),
          Text(_repo.split('/').last,
              style: const TextStyle(fontSize: 24, fontWeight: FontWeight.w600)),
          const SizedBox(width: 8),
          const Chip(label: Text('Public'), visualDensity: VisualDensity.compact),
          OutlinedButton.icon(
              onPressed: () => setState(() => _pinned = !_pinned),
              icon: Icon(_pinned ? Icons.push_pin : Icons.push_pin_outlined,
                  size: 16),
              label: Text(_pinned ? 'Pinned' : 'Pin')),
          const SizedBox(width: 8),
          OutlinedButton.icon(
              onPressed: () => setState(() => _watched = !_watched),
              icon: const Icon(Icons.visibility_outlined, size: 16),
              label: Text('Watch ${_watched ? 1 : 0} ▾')),
          const SizedBox(width: 8),
          OutlinedButton.icon(
              onPressed: () => _snack('Forked to phakphum12345/research-os'),
              icon: const Icon(Icons.call_split, size: 16),
              label: const Text('Fork 0 ▾')),
          const SizedBox(width: 8),
          OutlinedButton.icon(
              onPressed: () => setState(() => _starred = !_starred),
              icon: Icon(_starred ? Icons.star : Icons.star_border, size: 16),
              label: Text('Star ${_starred ? 1 : 0} ▾')),
        ]),
        const SizedBox(height: 4),
        const Text('Developer Access · Owner Approval · Flutter Code Tool',
            style: TextStyle(color: Color(0xFF0969DA), fontSize: 13)),
      ]);

  Widget _left() =>
      Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Wrap(crossAxisAlignment: WrapCrossAlignment.center, children: [
          DropdownButton<String>(
            value: _branch,
            items: ['main', 'develop', 'fix/developer-access']
                .map((e) => DropdownMenuItem(value: e, child: Text('⑂ $e')))
                .toList(),
            onChanged: (v) => setState(() => _branch = v!),
          ),
          TextButton(
              onPressed: () => _snack('Branches'),
              child: const Text('⑂ Branches')),
          TextButton(
              onPressed: () => _snack('Tags'), child: const Text('🏷 Tags')),
          OutlinedButton(
              onPressed: () => _snack('Go to file: ใช้ Filter files ใน Code Tool ด้านล่าง'),
              child: const Text('Go to file')),
          const SizedBox(width: 8),
          OutlinedButton(
              onPressed: () => _snack('New file'), child: const Text('+')),
          const SizedBox(width: 8),
          PopupMenuButton<String>(
            onSelected: (v) => setState(() {
              if (v == 'codespace') _tab = 3;
              if (v == 'clone') {
                _logs.add(
                    '\$ git clone https://github.com/phakphum12345/Drive-letter.git');
                _tab = 3;
              }
              if (v == 'zip') _snack('Download research-os-$_branch.zip');
            }),
            itemBuilder: (_) => const [
              PopupMenuItem(
                  value: 'clone', child: Text('⎘  Clone  HTTPS / SSH')),
              PopupMenuItem(
                  value: 'codespace',
                  child: Text('▦  Open in Agent Codespace')),
              PopupMenuItem(value: 'zip', child: Text('⬇  Download ZIP')),
            ],
            child: Container(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 9),
              decoration: BoxDecoration(
                  color: const Color(0xFF1F883D),
                  borderRadius: BorderRadius.circular(6)),
              child: const Text('<> Code  ▾',
                  style: TextStyle(
                      color: Colors.white, fontWeight: FontWeight.w600)),
            ),
          ),
        ]),
        const SizedBox(height: 14),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
              color: const Color(0xFFDDF4FF).withValues(alpha: .5),
              border: Border.all(color: const Color(0xFFB6E3FF)),
              borderRadius: BorderRadius.circular(6)),
          child:
              Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            const Text('Owner Approval Inbox',
                style: TextStyle(fontSize: 17, fontWeight: FontWeight.w700)),
            const SizedBox(height: 4),
            Text(_principal ?? 'Authenticated owner',
                key: const Key('developer-access-principal')),
            const SizedBox(height: 6),
            const Text(
                'การอนุมัติเป็นสิทธิ์ overlay เท่านั้น เจ้าของไฟล์ยังคง ownership และการเข้าถึงไฟล์เดิมเหมือนเดิม',
                style: TextStyle(fontSize: 13, color: Color(0xFF59636E))),
            const SizedBox(height: 12),
            Row(children: [
              OutlinedButton.icon(
                  onPressed: () => setState(() => _tab = 2),
                  icon: const Icon(Icons.call_split, size: 16),
                  label: Text('Contribute · ${_requests.length} pending ▾')),
              const SizedBox(width: 8),
              OutlinedButton.icon(
                  onPressed: _refresh,
                  icon: const Icon(Icons.sync, size: 16),
                  label: const Text('Sync fork ▾')),
            ]),
          ]),
        ),
        const SizedBox(height: 16),
        if (_tab == 3) _codespace(),
        FlutterCodeToolPage(
          client: widget.client,
          principal: _principal ?? 'Authenticated owner',
        ),
      ]);

  Widget _codespace() {
    final running = _agentStatus == 'Running';
    return Container(
      margin: const EdgeInsets.only(bottom: 16),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
          color: const Color(0xFF0D1117),
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: const Color(0xFF30363D))),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Row(children: [
          const Icon(Icons.smart_toy_outlined, color: Colors.white),
          const SizedBox(width: 8),
          const Text('Agent Codespace',
              style: TextStyle(
                  color: Colors.white,
                  fontSize: 17,
                  fontWeight: FontWeight.w600)),
          const SizedBox(width: 10),
          Chip(
              label: Text(_agentStatus),
              visualDensity: VisualDensity.compact,
              backgroundColor:
                  running ? Colors.orange.shade100 : Colors.green.shade100),
          const Spacer(),
          DropdownButton<String>(
            value: _model,
            dropdownColor: const Color(0xFF161B22),
            style: const TextStyle(color: Colors.white),
            items: ['qwen2.5-coder:3b', 'llama3.2:3b', 'qwen-local', 'llama-local']
                .map((e) => DropdownMenuItem(value: e, child: Text(e)))
                .toList(),
            onChanged: (v) => setState(() => _model = v!),
          ),
        ]),
        const SizedBox(height: 6),
        Text('research_os_flutter · $_branch · ${widget.client.baseUrl}',
            style: const TextStyle(color: Color(0xFF8B949E), fontSize: 13)),
        const SizedBox(height: 12),
        Row(children: [
          for (final src in ['local', 'github'])
            Padding(
              padding: const EdgeInsets.only(right: 8),
              child: ChoiceChip(
                label: Text(src == 'local' ? 'Local PC' : 'GitHub'),
                selected: _source == src,
                onSelected: (_) => setState(() => _source = src),
              ),
            ),
          const Spacer(),
          if (_source == 'github' && _repos.isNotEmpty)
            DropdownButton<String>(
              value: _repos.contains(_repo) ? _repo : _repos.first,
              dropdownColor: const Color(0xFF161B22),
              style: const TextStyle(color: Colors.white),
              items: _repos.map((e) => DropdownMenuItem(value: e, child: Text(e))).toList(),
              onChanged: (v) { if (v != null) { setState(() => _repo = v); _loadGh(''); } },
            ),
          IconButton(
            icon: const Icon(Icons.refresh, color: Colors.white),
            onPressed: () => _source == 'local' ? _loadLocal(_localPath) : _loadGh(_ghPath),
          ),
        ]),
        const SizedBox(height: 8),
        Text(
          _source == 'local'
              ? (_localPath.isEmpty ? 'This PC' : _localPath)
              : (_ghPath.isEmpty ? _repo : '$_repo/$_ghPath'),
          style: const TextStyle(color: Color(0xFF8B949E), fontSize: 12),
        ),
        const SizedBox(height: 8),
        Container(
          height: 420,
          decoration: BoxDecoration(
            color: const Color(0xFF161B22),
            borderRadius: BorderRadius.circular(6),
            border: Border.all(color: const Color(0xFF30363D)),
          ),
          child: Row(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            SizedBox(
              width: 300,
              child: ListView(
                children: [
                  if (_source == 'local' && _localPath.isNotEmpty)
                    ListTile(
                      dense: true,
                      leading: const Icon(Icons.arrow_upward, color: Color(0xFF8B949E), size: 18),
                      title: const Text('..', style: TextStyle(color: Colors.white)),
                      onTap: () => _loadLocal(_localParent),
                    ),
                  if (_source == 'github' && _ghPath.isNotEmpty)
                    ListTile(
                      dense: true,
                      leading: const Icon(Icons.arrow_upward, color: Color(0xFF8B949E), size: 18),
                      title: const Text('..', style: TextStyle(color: Colors.white)),
                      onTap: () => _loadGh(_ghPath.contains('/') ? _ghPath.substring(0, _ghPath.lastIndexOf('/')) : ''),
                    ),
                  ...(_source == 'local' ? _localItems : _ghItems).map((item) => ListTile(
                        dense: true,
                        leading: Icon(
                          item['type'] == 'dir' ? Icons.folder : Icons.description_outlined,
                          color: item['type'] == 'dir' ? const Color(0xFF54AEFF) : const Color(0xFF8B949E),
                          size: 18,
                        ),
                        title: Text(item['name'].toString(),
                            style: const TextStyle(color: Colors.white, fontSize: 13),
                            overflow: TextOverflow.ellipsis),
                        onTap: () => _source == 'local' ? _openLocal(item) : _openGh(item),
                      )),
                  if ((_source == 'local' ? _localItems : _ghItems).isEmpty)
                    const Padding(
                      padding: EdgeInsets.all(16),
                      child: Text('??????????? ?????? refresh ?????? ?????? error ?? terminal ????????',
                          style: TextStyle(color: Color(0xFF8B949E), fontSize: 12)),
                    ),
                ],
              ),
            ),
            const VerticalDivider(width: 1, color: Color(0xFF30363D)),
            Expanded(
              child: Padding(
                padding: const EdgeInsets.all(12),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(
                    _source == 'local' ? _localFile : _ghFile,
                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13),
                    overflow: TextOverflow.ellipsis,
                  ),
                  const SizedBox(height: 8),
                  Expanded(
                    child: SingleChildScrollView(
                      child: SelectableText(
                        (_source == 'local' ? _localContent : _ghContent).isEmpty
                            ? '??????????????????????????'
                            : (_source == 'local' ? _localContent : _ghContent),
                        style: const TextStyle(color: Color(0xFFC9D1D9), fontFamily: 'monospace', fontSize: 12),
                      ),
                    ),
                  ),
                ]),
              ),
            ),
          ]),
        ),
        const SizedBox(height: 14),
        Row(children: [
          Expanded(
            child: TextField(
              controller: _prompt,
              onSubmitted: (_) => _runAgent(),
              style: const TextStyle(color: Colors.white),
              decoration: InputDecoration(
                  hintText: 'สั่ง Agent เช่น เพิ่มหน้า Developer Access แบบ GitHub...',
                  hintStyle: const TextStyle(color: Color(0xFF8B949E)),
                  filled: true,
                  fillColor: const Color(0xFF161B22),
                  border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(6))),
            ),
          ),
          const SizedBox(width: 10),
          FilledButton.icon(
              onPressed: running ? null : _runAgent,
              style: FilledButton.styleFrom(
                  backgroundColor: const Color(0xFF1F883D)),
              icon: running
                  ? const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.play_arrow),
              label: const Text('Run Agent')),
          const SizedBox(width: 8),
          OutlinedButton(
              onPressed: () => setState(() {
                    _agentStatus = 'Stopped';
                    _logs.add('\$ codespace stop');
                  }),
              child: const Text('Stop')),
        ]),
        const SizedBox(height: 14),
        Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Expanded(
            child: Container(
              height: 170,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                  color: Colors.black,
                  borderRadius: BorderRadius.circular(6)),
              child: ListView(
                  children: _logs
                      .map((e) => Text(e,
                          style: const TextStyle(
                              color: Color(0xFF7EE787),
                              fontFamily: 'monospace',
                              fontSize: 13,
                              height: 1.5)))
                      .toList()),
            ),
          ),
          const SizedBox(width: 12),
          Expanded(
            child: Container(
              height: 170,
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                  color: const Color(0xFF161B22),
                  borderRadius: BorderRadius.circular(6)),
              child: Text(_agentDiff ?? '- // โค้ดเดิม\n+ // Agent: ${_prompt.text}',
                  style: const TextStyle(
                      color: Color(0xFFA5D6FF),
                      fontFamily: 'monospace',
                      height: 1.5)),
            ),
          ),
        ]),
        const SizedBox(height: 12),
        Wrap(spacing: 10, children: [
          FilledButton.icon(
              onPressed: () => setState(
                  () => _logs.add('✓ ใช้ Flutter Code Tool ด้านล่างเพื่อ Apply จริง')),
              icon: const Icon(Icons.check),
              label: const Text('Apply Change')),
          OutlinedButton.icon(
              onPressed: () => _snack('สร้าง Pull Request จาก $_branch แล้ว'),
              icon: const Icon(Icons.call_split),
              label: const Text('Create Pull Request')),
          OutlinedButton.icon(
              onPressed: () => setState(() {
                    _agentDiff = null;
                    _logs.add('↩ Discarded changes');
                  }),
              icon: const Icon(Icons.restart_alt),
              label: const Text('Discard')),
        ]),
      ]),
    );
  }

  Widget _right() {
    Widget item(IconData i, String t) => Padding(
          padding: const EdgeInsets.symmetric(vertical: 5),
          child: InkWell(
              onTap: () => _snack(t),
              child: Row(children: [
                Icon(i, size: 17),
                const SizedBox(width: 8),
                Text(t)
              ])),
        );
    return Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
      const Row(children: [
        Text('About',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
        Spacer(),
        Icon(Icons.settings_outlined, size: 18)
      ]),
      const SizedBox(height: 10),
      const Text('No description, website, or topics provided.',
          style:
              TextStyle(fontStyle: FontStyle.italic, color: Color(0xFF59636E))),
      const SizedBox(height: 10),
      item(Icons.menu_book_outlined, 'Readme'),
      item(Icons.balance_outlined, 'License'),
      item(Icons.people_outline, 'Contributing'),
      item(Icons.shield_outlined, 'Security policy'),
      item(Icons.show_chart, 'Activity'),
      item(Icons.star_border, '${_starred ? 1 : 0} stars'),
      item(Icons.visibility_outlined, '${_watched ? 1 : 0} watching'),
      item(Icons.call_split, '0 forks'),
      const Divider(height: 36),
      const Text('Releases',
          style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
      const SizedBox(height: 8),
      const Text('No releases published',
          style: TextStyle(color: Color(0xFF59636E))),
      TextButton(
          onPressed: () => _snack('Create a new release'),
          child: const Text('Create a new release')),
      const Divider(height: 36),
      Row(children: [
        const Text('Deployments',
            style: TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
        const SizedBox(width: 8),
        Chip(
            label: Text('${_grants.length}'),
            visualDensity: VisualDensity.compact),
      ]),
      const SizedBox(height: 8),
      const Row(children: [
        Icon(Icons.check_circle, color: Color(0xFF1F883D), size: 18),
        SizedBox(width: 8),
        Text('github-pages', style: TextStyle(fontWeight: FontWeight.w600)),
        SizedBox(width: 8),
        Text('1 hour ago', style: TextStyle(color: Color(0xFF59636E))),
      ]),
      const SizedBox(height: 8),
      Row(children: [
        const Icon(Icons.check_circle, color: Color(0xFF1F883D), size: 18),
        const SizedBox(width: 8),
        Expanded(
            child: Text('local-api ${widget.client.baseUrl}',
                style: const TextStyle(fontWeight: FontWeight.w600),
                overflow: TextOverflow.ellipsis)),
      ]),
    ]);
  }

  Widget _statusBar() => Container(
        height: 30,
        padding: const EdgeInsets.symmetric(horizontal: 16),
        decoration: const BoxDecoration(
            border: Border(top: BorderSide(color: Color(0xFFD1D9E0)))),
        child: const Row(children: [
          Icon(Icons.circle, size: 8, color: Colors.blue),
          SizedBox(width: 6),
          Text('Research OS', style: TextStyle(fontSize: 12)),
          Spacer(),
          Text('Agents   Memory   Workspace   Local API',
              style: TextStyle(fontSize: 12)),
        ]),
      );
}

class _RequestCard extends StatelessWidget {
  const _RequestCard({
    required this.request,
    required this.onApprove,
    required this.onApproveReadOnly,
    required this.onReject,
  });

  final Map<String, dynamic> request;
  final VoidCallback onApprove;
  final VoidCallback onApproveReadOnly;
  final VoidCallback onReject;

  @override
  Widget build(BuildContext context) {
    final scopes = (request['requested_scopes'] as List? ?? const []).join(', ');
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: Padding(
        padding: const EdgeInsets.all(16),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: <Widget>[
            Row(
              children: <Widget>[
                Expanded(
                    child: Text(
                        request['resource_name']?.toString() ??
                            request['resource_id']?.toString() ??
                            'Resource',
                        style: const TextStyle(fontWeight: FontWeight.w800))),
                const Chip(label: Text('PENDING')),
              ],
            ),
            Text('Developer: ${request['developer_id'] ?? '-'}'),
            Text('Workspace: ${request['workspace_id'] ?? '-'}'),
            Text('Scope ที่ขอ: $scopes'),
            const SizedBox(height: 8),
            Text(request['purpose']?.toString() ?? ''),
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              runSpacing: 8,
              children: <Widget>[
                FilledButton.icon(
                    onPressed: onApprove,
                    icon: const Icon(Icons.check),
                    label: const Text('อนุมัติ 1 ชม.')),
                OutlinedButton.icon(
                    onPressed: onApproveReadOnly,
                    icon: const Icon(Icons.visibility_outlined),
                    label: const Text('Read-only 1 ชม.')),
                TextButton.icon(
                    onPressed: onReject,
                    icon: const Icon(Icons.close),
                    label: const Text('ปฏิเสธ')),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _GrantCard extends StatelessWidget {
  const _GrantCard({required this.grant, required this.onRevoke});
  final Map<String, dynamic> grant;
  final VoidCallback onRevoke;

  @override
  Widget build(BuildContext context) {
    final scopes = (grant['scopes'] as List? ?? const []).join(', ');
    return Card(
      margin: const EdgeInsets.only(bottom: 10),
      child: ListTile(
        leading: const Icon(Icons.verified_user_outlined),
        title: Text(grant['resource_name']?.toString() ??
            grant['resource_id']?.toString() ??
            'Resource'),
        subtitle: Text(
            'Developer: ${grant['developer_id'] ?? '-'}\nScopes: $scopes\nOwner access unchanged: ${grant['owner_access_unchanged'] == true ? 'Yes' : 'Unknown'}'),
        isThreeLine: true,
        trailing: TextButton(onPressed: onRevoke, child: const Text('Revoke')),
      ),
    );
  }
}

class _EmptyCard extends StatelessWidget {
  const _EmptyCard({required this.message});
  final String message;

  @override
  Widget build(BuildContext context) => Card(
        child: Padding(
          padding: const EdgeInsets.all(18),
          child: Row(children: <Widget>[
            const Icon(Icons.inbox_outlined),
            const SizedBox(width: 10),
            Text(message)
          ]),
        ),
      );
}

class _SignedOutState extends StatelessWidget {
  const _SignedOutState(
      {required this.error, required this.baseUrl, required this.onRetry});
  final String? error;
  final String baseUrl;
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 560),
        child: Card(
          margin: const EdgeInsets.all(24),
          child: Padding(
            padding: const EdgeInsets.all(24),
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: <Widget>[
                const Icon(Icons.lock_person_outlined, size: 48),
                const SizedBox(height: 12),
                const Text('ต้องลงชื่อเข้าใช้ในฐานะเจ้าของไฟล์',
                    style:
                        TextStyle(fontSize: 18, fontWeight: FontWeight.w800)),
                const SizedBox(height: 8),
                const Text(
                    'Research OS จะไม่รับ Developer ID จาก client โดยตรง การยืนยันตัวตนต้องผ่าน trusted identity gateway ของ Developer Platform'),
                const SizedBox(height: 8),
                SelectableText(baseUrl,
                    style: Theme.of(context).textTheme.bodySmall),
                if (error != null) ...<Widget>[
                  const SizedBox(height: 10),
                  Text(error!,
                      style: TextStyle(
                          color: Theme.of(context).colorScheme.error))
                ],
                const SizedBox(height: 16),
                FilledButton.icon(
                    onPressed: onRetry,
                    icon: const Icon(Icons.refresh),
                    label: const Text('ตรวจสถานะอีกครั้ง')),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
