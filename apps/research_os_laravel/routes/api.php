<?php

use Illuminate\Http\JsonResponse;
use Illuminate\Support\Facades\Route;
use ResearchOS\Platform\Http\PlatformController;
use ResearchOS\Platform\Http\VersionController;

$health = static fn (): JsonResponse => response()->json([
    'service' => 'research-os-laravel-platform',
    'status' => 'ok',
    'contract_version' => '1.0.0',
]);

$ready = static fn (): JsonResponse => response()->json([
    'service' => 'research-os-laravel-platform',
    'status' => 'ready',
    'contract_version' => '1.0.0',
]);

Route::get('/health', $health);
Route::get('/ready', $ready);

Route::prefix('v1')->group(function () use ($health, $ready): void {
    Route::get('/health', $health);
    Route::get('/ready', $ready);
    Route::get('/platform/operations', [PlatformController::class, 'operations']);
    Route::post('/platform/tools', [PlatformController::class, 'tool']);
    Route::post('/platform/control', [PlatformController::class, 'control']);
    Route::post('/platform/identity', [PlatformController::class, 'identity']);
    Route::post('/platform/authorization', [PlatformController::class, 'authorization']);
    Route::post('/platform/workflow', [PlatformController::class, 'workflow']);
    Route::post('/platform/messaging', [PlatformController::class, 'messaging']);
    Route::post('/platform/evidence', [PlatformController::class, 'evidence']);
    Route::post('/platform/audit', [PlatformController::class, 'audit']);
    Route::post('/platform/version/check', [VersionController::class, 'check']);
});


$rosProxy = static function (string $path) {
    set_time_limit(320);
    $url = 'http://127.0.0.1:8787' . $path;
    $qs = request()->getQueryString();
    if ($qs) { $url .= '?' . $qs; }
    $http = \Illuminate\Support\Facades\Http::acceptJson()->timeout(320);
    $session = (env('RESEARCH_OS_SESSION') ?: getenv('RESEARCH_OS_SESSION') ?: null) ?? ($_COOKIE['research_os_session'] ?? null);
    if ($session) {
        $http = $http->withHeaders(['X-Research-OS-Session' => $session]);
    }
    $syncKey = env('RESEARCH_OS_SYNC_KEY') ?: getenv('RESEARCH_OS_SYNC_KEY') ?: null;
    if ($syncKey) {
        $http = $http->withHeaders(['X-Research-OS-Sync-Key' => $syncKey]);
    }
    $response = request()->isMethod('GET')
        ? $http->get($url)
        : $http->withBody(request()->getContent() ?: '{}', 'application/json')->send('POST', $url);
    return response($response->body(), $response->status())
        ->header('Content-Type', 'application/json');
};

Route::match(['GET', 'POST'], '/v1/google-workspace/oauth/{action}', function (string $action) use ($rosProxy) {
    abort_unless(in_array($action, ['status', 'start', 'disconnect'], true), 404);
    return $rosProxy('/v1/google-workspace/oauth/' . $action);
});

Route::get('/v1/google-workspace/dashboard', fn () => $rosProxy('/v1/google-workspace/dashboard'));
Route::get('/v1/auth/status', fn () => $rosProxy('/v1/auth/status'));

Route::get('/v1/emulator/tools', fn () => $rosProxy('/v1/emulator/tools'));
Route::post('/v1/emulator/run', fn () => $rosProxy('/v1/emulator/run'));
Route::match(['GET', 'POST'], '/owner/schedule/previews/{id}/{action?}', function (string $id, ?string $action = null) use ($rosProxy) {
    abort_unless(preg_match('/^[A-Za-z0-9_-]+$/', $id), 404);
    abort_unless($action === null || $action === 'confirm', 404);
    return $rosProxy('/owner/schedule/previews/' . $id . ($action ? '/' . $action : ''));
});

Route::get('/v1/github/accounts', fn () => $rosProxy('/v1/github/accounts'));
Route::get('/v1/github/repositories', fn () => $rosProxy('/v1/github/repositories'));
Route::get('/v1/github/dashboard', fn () => $rosProxy('/v1/github/dashboard'));
Route::get('/v1/jobs', fn () => $rosProxy('/api/v1/jobs'));
Route::get('/v1/projects', fn () => $rosProxy('/v1/projects'));
Route::get('/v1/providers', fn () => $rosProxy('/v1/providers'));
Route::get('/v1/observability/metrics', fn () => $rosProxy('/v1/observability/metrics'));
Route::get('/v1/ai/connections', fn () => $rosProxy('/v1/ai/connections'));
Route::get('/v1/memory/search', fn () => $rosProxy('/v1/memory/search'));
Route::get('/v1/knowledge/artifacts', fn () => $rosProxy('/v1/knowledge/artifacts'));
Route::get('/v1/knowledge/graph', fn () => $rosProxy('/v1/knowledge/graph'));
Route::get('/v1/control-center/packages', fn () => $rosProxy('/v1/control-center/packages'));
Route::get('/v1/control-center/audits', fn () => $rosProxy('/v1/control-center/audits'));
Route::get('/v1/conversations/cloud', fn () => $rosProxy('/v1/conversations/cloud'));
Route::get('/v1/copilot/context', fn () => $rosProxy('/v1/copilot/context'));
Route::post('/v1/copilot/chat', fn () => $rosProxy('/v1/copilot/chat'));
Route::post('/v1/launch-desk/run', fn () => $rosProxy('/v1/launch-desk/run'));
Route::post('/v1/google-workspace/services', fn () => $rosProxy('/v1/google-workspace/services'));
Route::get('/v1/auth/providers', fn () => $rosProxy('/v1/auth/providers'));
Route::post('/v1/auth/providers/login', fn () => $rosProxy('/v1/auth/providers/login'));
Route::post('/v1/ai/generate', fn () => $rosProxy('/v1/ai/generate'));
Route::post('/v1/ai/answer-with-memory', fn () => $rosProxy('/v1/ai/answer-with-memory'));
Route::post('/v1/memory/commit', fn () => $rosProxy('/v1/memory/commit'));
Route::post('/v1/conversations/analyze', fn () => $rosProxy('/v1/conversations/analyze'));
Route::get('/v1/platform/work-checkpoints', fn () => $rosProxy('/v1/platform/work-checkpoints'));
Route::post('/v1/platform/work-checkpoints', fn () => $rosProxy('/v1/platform/work-checkpoints'));
Route::post('/v1/platform/work-checkpoints/resume', fn () => $rosProxy('/v1/platform/work-checkpoints/resume'));
Route::get('/owner/health', fn () => $rosProxy('/owner/health'));
Route::post('/v1/auth/signout', fn () => $rosProxy('/v1/auth/signout'));
Route::get('/v1/auth/google/status', fn () => $rosProxy('/v1/auth/google/status'));
Route::post('/v1/auth/google/signout', fn () => $rosProxy('/v1/auth/google/signout'));
Route::post('/v1/auth/pairing/start', fn () => $rosProxy('/v1/auth/pairing/start'));
Route::get('/v1/auth/pairing/status', fn () => $rosProxy('/v1/auth/pairing/status'));
Route::post('/v1/auth/pairing/cancel', fn () => $rosProxy('/v1/auth/pairing/cancel'));
