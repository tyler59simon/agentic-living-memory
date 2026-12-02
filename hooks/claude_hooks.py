"""Native Claude Code lifecycle adapter; installed directly, without a plugin."""
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from hooks._io import emit

NAMES={'session-start':'SessionStart','user-prompt':'UserPromptSubmit','subagent-start':'SubagentStart','pre-tool-use':'PreToolUse','session-end':'SessionEnd','pre-compact':'PreCompact'}
# Only context-bearing events report an unavailable store; per-tool banners would be noise.
REPORTING={'session-start','user-prompt'}

def factory_subagent(event,payload):
    """Factory has no SubagentStart and sends no agent_id. A Task subagent runs as its own session whose SessionStart names
    the caller in calling_session_id: mark that session, answer its start as a subagent start in the caller's session (so the
    propose command it names files drafts where the main agent's Stop finds them) and give its later hooks the agent_id that
    the runtime's subagent guards read. Unverified in a live Factory session."""
    session=str(payload.get('session_id') or '')
    if not session or payload.get('agent_id') or payload.get('agentId'):return event
    from core.storage import resolve_root
    from core.runtime import _pointer,_update
    from core.repository import read_json
    root=resolve_root()[0]
    if event=='session-start' and payload.get('calling_session_id'):
        _update(root,session,lambda s:s.update(subagent_session=True))
    else:
        state=read_json(_pointer(root,session),{})
        if not (isinstance(state,dict) and state.get('subagent_session')):return event
    payload['agent_id']=session
    if event!='session-start':return event
    payload['session_id']=str(payload['calling_session_id'])
    return 'subagent-start'

def handle(event,payload,harness='claude'):
    from core.runtime import process
    hook_event=NAMES.get(event,event)
    if harness=='factory':event=factory_subagent(event,payload)
    result=process(harness,event,payload)
    out={}
    if result.get('context'):out['hookSpecificOutput']={'hookEventName':hook_event,'additionalContext':result['context']}
    for decision in ('deny','ask','allow'):
        if result.get(decision):
            # A file hint (additionalContext) and a permission decision travel together. The runtime asks only Claude Code;
            # any other host on this wire shape (Factory) is refused instead, never left to run the call.
            native=decision if decision!='ask' or harness=='claude' else 'deny'
            out.setdefault('hookSpecificOutput',{'hookEventName':'PreToolUse'}).update(permissionDecision=native,permissionDecisionReason=result[decision])
            # alm-write calls get the session added (core/runtime.py mcp_write_decision); Claude Code applies updatedInput to MCP tools.
            if decision=='allow' and harness=='claude' and result.get('updated_input'):out['hookSpecificOutput']['updatedInput']=result['updated_input']
            break
    if result.get('continue_reason'):
        if harness=='claude':
            # Claude Code continues the turn on Stop additionalContext like decision=block, with the same loop
            # protections, but labels it "Stop hook feedback" instead of a hook error.
            out['hookSpecificOutput']={'hookEventName':'Stop','additionalContext':result['continue_reason']}
        else:out.update(decision='block',reason=result['continue_reason'])
    if result.get('warning'):out['systemMessage']=result['warning']
    return out

def main(harness='claude'):
    event=sys.argv[1] if len(sys.argv)>1 else ''
    try:
        from hooks._io import read_payload
        payload=read_payload()
        if event=='pre-tool-use':
            # Read, Glob and Grep reach this hook only to find codebase maps; once a repo needs nothing, skip the runtime.
            from core.hookfast import quick
            fast=quick(payload)
            if fast is not None:
                emit(fast)
                return 0
        if event=='pre-compact':
            # PreCompact stdout is not a JSON reply: Claude Code hands it to the summarizer as instructions.
            from core.runtime import process
            text=process(harness,event,payload).get('instructions')
            if text:sys.stdout.write(text+'\n')
            return 0
        out=handle(event,payload,harness)
    except Exception as exc:  # A memory failure must never break the host session.
        if event=='pre-compact':return 0  # any stdout would become summary instructions
        out={'systemMessage':'Living Memory unavailable: '+str(exc)[:300]} if event in REPORTING else {}
    emit(out)
    return 0

if __name__=='__main__':raise SystemExit(main())
