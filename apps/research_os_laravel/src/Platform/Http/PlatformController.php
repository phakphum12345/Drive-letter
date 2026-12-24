<?php
declare(strict_types=1);
namespace ResearchOS\Platform\Http;
use Illuminate\Http\JsonResponse;
use Illuminate\Http\Request;
use ResearchOS\Platform\Application\ControlApplicationService;
use ResearchOS\Platform\Application\OperationsApplicationService;
use ResearchOS\Platform\Application\ToolApplicationService;
use ResearchOS\Platform\Contracts\AuditGateway;
use ResearchOS\Platform\Contracts\AuthorizationGateway;
use ResearchOS\Platform\Contracts\EvidenceGateway;
use ResearchOS\Platform\Contracts\IdentityGateway;
use ResearchOS\Platform\Contracts\MessagingGateway;
use ResearchOS\Platform\Contracts\WorkflowGateway;
final class PlatformController {
    public function __construct(
        private readonly ToolApplicationService $tools,
        private readonly ControlApplicationService $control,
        private readonly OperationsApplicationService $operations,
        private readonly RequestContextFactory $contexts,
        private readonly IdentityGateway $identity,
        private readonly AuthorizationGateway $authorization,
        private readonly WorkflowGateway $workflow,
        private readonly MessagingGateway $messaging,
        private readonly EvidenceGateway $evidence,
        private readonly AuditGateway $audit,
    ) {}
    public function tool(Request $request): JsonResponse {
        $data=$request->validate(['tool'=>['required','string'],'input'=>['array']]);
        return response()->json($this->tools->invoke($this->contexts->from($request),$data['tool'],$data['input']??[]));
    }
    public function control(Request $request): JsonResponse {
        $command=$request->validate(['command'=>['required','array']])['command'];
        return response()->json($this->control->execute($this->contexts->from($request),$command));
    }
    public function operations(): JsonResponse { return response()->json($this->operations->snapshot()); }
    public function identity(Request $request): JsonResponse {
        return response()->json(['identity'=>$this->identity->resolve($this->contexts->from($request))]);
    }
    public function authorization(Request $request): JsonResponse {
        $data=$request->validate(['capability'=>['required','string'],'resource'=>['required','string']]);
        $decision=$this->authorization->decide($this->contexts->from($request),$data['capability'],$data['resource']);
        return response()->json(['decision'=>$decision->value,'capability'=>$data['capability'],'resource'=>$data['resource']]);
    }
    public function workflow(Request $request): JsonResponse {
        $data=$request->validate(['command'=>['required','string'],'payload'=>['array']]);
        return response()->json($this->workflow->dispatch($this->contexts->from($request),$data['command'],$data['payload']??[]));
    }
    public function messaging(Request $request): JsonResponse {
        $data=$request->validate(['topic'=>['required','string'],'payload'=>['array']]);
        return response()->json(['message_id'=>$this->messaging->publish($this->contexts->from($request),$data['topic'],$data['payload']??[]),'topic'=>$data['topic']]);
    }
    public function evidence(Request $request): JsonResponse {
        $data=$request->validate(['evidence'=>['required','array']]);
        return response()->json(['evidence_id'=>$this->evidence->record($this->contexts->from($request),$data['evidence'])]);
    }
    public function audit(Request $request): JsonResponse {
        $data=$request->validate(['event'=>['required','array']]);
        return response()->json(['audit_id'=>$this->audit->record($this->contexts->from($request),$data['event'])]);
    }
}
