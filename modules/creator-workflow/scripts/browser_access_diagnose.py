"""Read-only routing for host permission, extension and rendering failures."""
import argparse,json,tomllib
from pathlib import Path
FLAGS=('browser_use','browser_use_external','in_app_browser','computer_use','browser_use_full_cdp_access')
CORE_CAPABILITIES=('visible_new_tab','navigation','dom_read','asset_export','screenshot_visual','resume')

def core_validation(job):
    """Summarize supplied actual test records; never probe or infer capabilities."""
    requested=job.get('requested_browser','unspecified')
    browser_selected=isinstance(requested,str) and requested in ('chrome','edge','owl','iab')
    records=job.get('capability_evidence',{})
    states={}
    for key in CORE_CAPABILITIES:
        item=records.get(key,{})
        if not isinstance(item,dict) or type(item.get('passed'))is not bool or not item.get('evidence_ref'):
            states[key]='not_verified'
        elif item.get('browser')!=requested:
            states[key]='different_browser'
        else:states[key]='passed' if item.get('passed')is True else 'failed'
    return {'requested_browser':requested,'state':'ready' if browser_selected and all(value=='passed' for value in states.values()) else 'incomplete','capabilities':states,'evidence_scope':'supplied_test_records_not_independently_probed','next':'codex_complete_missing_capabilities_on_requested_browser' if browser_selected else 'codex_resolve_customer_selected_browser'}

def read_browser_flags(files):
    results=[]
    for entry in files:
        path=Path(entry['path']);label=entry.get('label','unspecified');record={'label':label if label in ('user','project','managed','system') else 'unspecified','file_name':path.name}
        if path.name not in ('config.toml','requirements.toml') or not path.is_absolute():
            record['state']='unsupported_configuration_path';results.append(record);continue
        try:
            with path.open('rb') as stream:data=tomllib.load(stream)
            features=data.get('features',{})
            record.update(state='read_only',flags={key:features[key] for key in FLAGS if type(features.get(key))is bool})
        except (OSError,ValueError):record['state']='configuration_unreadable'
        results.append(record)
    return results

def diagnose(job):
    observed=job.get('observed',{});status=job.get('bridge_status',{})
    sources=read_browser_flags(job.get('configuration_files',[]))
    surface=job.get('host_surface','unknown');surface=surface if surface in ('work','codex') else 'unknown'
    result={'schema':1,'host_surface':surface,'configuration_sources':sources,'credential_reads':0,'network_requests':0,'settings_modified':False,'browser_login':'not_diagnosed','official_settings_link':'codex://settings/browser-use'}
    disabled='Local browser use is disabled in Work settings' in str(observed.get('tool_error',''))
    personal=observed.get('local_browser_setting','unknown')
    if personal=='locked' or observed.get('effective_policy_denied')is True:
        result.update(state='restricted',reason='effective_host_policy_denies_browser',next='record_actual_policy_source_do_not_override_locally',automatic_repair=False)
    elif disabled or personal=='off':
        mismatch=disabled and personal=='on'
        can_write=bool(observed.get('supported_setting_write_available')is True and observed.get('customer_authorized_personal_setting_change')is True and not mismatch)
        result.update(state='host_setting_action_required',reason='host_setting_not_effective_in_current_session' if mismatch else 'host_local_browser_gate_closed',next='verify_correct_host_profile_policy_and_current_tool_binding' if mismatch else 'open_correct_host_browser_settings_and_use_supported_personal_setting_flow',automatic_repair=can_write,automatic_repair_scope='supported_personal_setting_only' if can_write else 'diagnosis_and_open_settings_only')
    elif status.get('running')is False:
        result.update(state='technical_failed',reason='daemon_not_running',next='codex_idempotent_start_without_restarting_shared_services',automatic_repair=True)
    elif status.get('extension_connected')is False:
        result.update(state='connection_action_required',reason='extension_not_connected',next='codex_check_actual_browser_extension_address_and_authorization',automatic_repair=False)
    elif observed.get('browser_tab_count')==0:
        result.update(state='navigation_probe_required',reason='no_available_browser_tabs',next='codex_attempt_authorized_business_url_navigation_then_diagnose_actual_error_before_requesting_manual_open',automatic_repair=True,automatic_repair_scope='normal_authorized_navigation_only')
    elif observed.get('dom_read_passed')is True and observed.get('screenshot_visual_passed')is not True:
        result.update(state='rendering_validation_pending',reason='dom_is_not_screenshot_paint_proof',next='codex_validate_viewport_rendering_and_actual_pixels',automatic_repair=True)
    elif observed.get('dom_read_passed')is True and observed.get('screenshot_visual_passed')is True:
        result.update(state='business_sample_passed',reason='one_business_page_and_screenshot_verified',next='continue_remaining_authorized_capture',automatic_repair=False)
    else:result.update(state='diagnosis_pending',reason='insufficient_current_host_evidence',next='codex_inspect_current_host_settings_and_supported_read_only_tools',automatic_repair=False)
    if job.get('host_surface')=='work':result['configuration_limit']='local_codex_toml_is_not_proof_of_work_preference_state'
    result['core_browser_validation']=core_validation(job)
    if result['state']=='restricted' or disabled or personal=='off':
        result['core_browser_validation']['state']='blocked_by_current_host_permission'
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--input',type=Path,required=True);parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    result=diagnose(json.loads(args.input.read_text(encoding='utf-8-sig')))
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=True))
