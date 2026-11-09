"""Report safe browser onboarding states without navigating or changing services."""
import argparse,json,subprocess
from pathlib import Path

def classify(status,expected='2.0.24'):
    if not status.get('running'):return {'state':'technical_failed','reason':'daemon_not_running','next':'codex_start_daemon'}
    if str(status.get('version','')).lstrip('v')!=expected:
        return {'state':'engineering_pending','reason':'running_daemon_version_mismatch','next':'codex_plan_shared_service_update_without_losing_tasks'}
    if not status.get('extension_connected'):
        return {'state':'customer_action_required','reason':'extension_not_connected','next':'codex_open_official_extension_authorization'}
    if str(status.get('extension_version','')).lstrip('v').split('.')[:2]!=expected.split('.')[:2]:
        return {'state':'engineering_pending','reason':'extension_protocol_version_mismatch','next':'codex_resolve_version_pairing'}
    return {'state':'connected_unverified','validation':'daemon_and_extension_status_only','business_sample':'not_run','next':'codex_probe_available_tabs'}

def inspect_tabs(status,bridge,expected='2.0.24'):
    result=classify(status,expected)
    if result['state']!='connected_unverified':return result
    try:
        tabs=bridge.call('list_browser_tabs').get('tabs',[])
        if not tabs:return {'state':'navigation_probe_required','reason':'no_browser_tabs_available','next':'codex_attempt_authorized_business_url_navigation_then_diagnose_actual_error_before_requesting_manual_open','login':'not_checked','business_sample':'not_run','manual_open_required':False}
        return {'state':'browser_tabs_available','tabs_count':len(tabs),'navigation':'not_probed','screenshot':'not_probed','business_sample':'not_run','next':'codex_select_attach_and_validate_business_page'}
    except Exception as error:
        return {'state':getattr(error,'state','technical_failed'),'reason':getattr(error,'code','browser_capability_probe_failed'),'diagnostics':getattr(error,'diagnostics',{}),'login':'not_checked','business_sample':'not_run'}

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--binary',type=Path,required=True);p.add_argument('--output',type=Path,required=True);p.add_argument('--status-only',action='store_true');a=p.parse_args()
    try:
        r=subprocess.run([str(a.binary),'status'],capture_output=True,timeout=15)
        status=json.loads(r.stdout.decode('utf-8-sig'));result=classify(status)
        if not a.status_only:
            from creator_capture import Bridge
            result=inspect_tabs(status,Bridge('workbench-browser-preflight',binary=a.binary))
        result['observed']={k:status.get(k) for k in ['running','version','extension_connected','extension_version','port','addr']}
    except Exception:result={'state':'technical_failed','reason':'daemon_status_unreadable','next':'codex_inspect_installation'}
    a.output.parent.mkdir(parents=True,exist_ok=True);a.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result))
