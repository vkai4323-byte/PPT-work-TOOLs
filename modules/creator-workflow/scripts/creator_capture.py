"""Capture real creator profiles from a UTF-8 job file through WebBridge."""
import argparse
import datetime as dt
import hashlib
import json
import re
import sys
import time
import subprocess
from contextlib import contextmanager
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

def validate_job(job):
    if not isinstance(job.get('session'), str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,80}',job['session']):
        raise ValueError('invalid_session')
    seen=set()
    if job.get('viewport_mode') not in (None,'natural','fixed'):raise ValueError('invalid_viewport_mode')
    if job.get('host_browser_permission','unknown') not in ('unknown','allowed','denied'):raise ValueError('invalid_host_browser_permission')
    if job.get('attached_tab_id') is not None and not re.fullmatch(r'[0-9]{1,16}',str(job['attached_tab_id'])):raise ValueError('invalid_attached_tab_id')
    for person in job.get('creators',[]):
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}',str(person.get('key',''))): raise ValueError('invalid_key')
        if person['key'] in seen: raise ValueError('duplicate_key')
        seen.add(person['key'])
        if person.get('platform') not in ('douyin','bilibili'): raise ValueError('invalid_platform')
        if not isinstance(person.get('identity'),str) or not person['identity'].isdigit(): raise ValueError('identity_must_be_digit_string')
        if not isinstance(person.get('name'),str) or not person['name'].strip(): raise ValueError('missing_name')
    if not seen: raise ValueError('empty_creators')

class BridgeError(RuntimeError):
    def __init__(self,code,state='technical_failed',http_status=None,provider_code=None):
        super().__init__(code);self.code=code;self.state=state
        self.diagnostics={k:v for k,v in {'http_status':http_status,'provider_code':provider_code}.items() if v is not None}

def protocol_error(result,http_status=None):
    error=result.get('error',{}) if isinstance(result,dict) else {}
    code=error.get('code','') if isinstance(error,dict) else ''
    message=str(error.get('message','')) if isinstance(error,dict) else str(error)
    safe_code=code if ((isinstance(code,str) and re.fullmatch(r'[A-Za-z0-9_-]{1,64}',code)) or (type(code)is int and -99999<=code<=99999)) else None
    if 'Local browser use is disabled in Work settings' in message:
        return BridgeError('local_browser_permission_disabled','customer_action_required',http_status,safe_code)
    if code in ('permission_denied','access_denied'):
        return BridgeError('browser_permission_denied','customer_action_required',http_status,safe_code)
    if message.strip()=='Owl extension-created tabs must be active.':
        return BridgeError('owl_requires_active_tabs','engineering_pending',http_status,safe_code)
    if 'Creating browser windows from extensions is not supported in Owl' in message:
        return BridgeError('owl_no_existing_window','customer_action_required',http_status,safe_code)
    if 'Unable to capture screenshot' in message:
        error=BridgeError('screenshot_unavailable','technical_failed',http_status,safe_code)
        if '-32000' in message or code==-32000:error.diagnostics['cdp_code']=-32000
        return error
    if code in ('extension_not_connected','not_logged_in','login_required','no_current_tab','no_tab'):
        return BridgeError(code,'customer_action_required',http_status,safe_code)
    if code in ('unsupported_action','unknown_action','version_mismatch'):
        return BridgeError(code,'engineering_pending',http_status,safe_code)
    return BridgeError('bridge_http_error' if http_status else 'bridge_action_failed','technical_failed',http_status,safe_code)

def validated_address(address):
    parsed=urllib.parse.urlsplit(address)
    if parsed.scheme!='http' or parsed.hostname not in ('127.0.0.1','localhost') or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
        raise ValueError('only_local_bridge_address_allowed')
    if not parsed.port or not 1<=parsed.port<=65535:raise ValueError('invalid_bridge_port')
    return 'http://127.0.0.1:'+str(parsed.port)

def discover_address(binary=None):
    binary=Path(binary) if binary else Path.home()/'.kimi-webbridge/bin/kimi-webbridge.exe'
    if binary.is_file():
        try:
            result=subprocess.run([str(binary),'status'],capture_output=True,timeout=15)
            status=json.loads(result.stdout.decode('utf-8-sig'))
            if status.get('running') and status.get('port'):return validated_address('http://127.0.0.1:'+str(status['port']))
            if status.get('addr'):return validated_address('http://'+status['addr'])
        except (ValueError,OSError,subprocess.TimeoutExpired):pass
    return 'http://127.0.0.1:10086'

class Bridge:
    def __init__(self,session,address=None,binary=None,tab_id=None,viewport_mode=None,host_permission='unknown'):
        self.session=session;self.address=validated_address(address) if address else discover_address(binary)
        self.tab_id=tab_id;self.attached=False;self.navigation_mode='multi_tab';self.original_url=None
        self.viewport_mode=viewport_mode;self.cleanup_failures=[]
        if host_permission not in ('unknown','allowed','denied'):raise ValueError('invalid_host_browser_permission')
        self.host_permission=host_permission
    def _send(self,action,args=None):
        if self.host_permission=='denied':raise BridgeError('local_browser_permission_disabled','customer_action_required')
        body=json.dumps({'action':action,'args':args or {},'session':self.session},ensure_ascii=False).encode('utf-8')
        request=urllib.request.Request(self.address+'/command',data=body,headers={'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(request,timeout=45) as response: result=json.load(response)
        except urllib.error.HTTPError as error:
            try:payload=json.loads(error.read(65536).decode('utf-8'))
            except (ValueError,UnicodeError):payload={}
            raise protocol_error(payload,error.code) from None
        except TimeoutError:raise BridgeError('bridge_timeout') from None
        except (urllib.error.URLError,OSError):raise BridgeError('bridge_connection_failed') from None
        except ValueError:raise BridgeError('bridge_protocol_mismatch') from None
        if not isinstance(result,dict):raise BridgeError('bridge_protocol_mismatch')
        if not result.get('ok'):
            raise protocol_error(result)
        return result['data']
    def call(self,action,args=None):
        args=dict(args or {})
        if action=='navigate':
            if self.tab_id is not None and not self.attached:
                original=self._send('attach_tab',{'tabId':self.tab_id});self.attached=True
                candidate=original.get('url','')
                if urllib.parse.urlsplit(candidate).scheme in ('http','https'):self.original_url=candidate
            if self.navigation_mode=='single_tab':args['newTab']=False
        try:return self._send(action,args)
        except BridgeError as error:
            if error.code=='local_browser_permission_disabled':self.host_permission='denied'
            if action!='navigate' or not args.get('newTab') or error.code!='owl_requires_active_tabs':raise
            # Only reuse a tab explicitly attached by the caller or owned by this task.
            # Never borrow or navigate a random user tab to evade a permission denial.
            if not self.attached:
                tabs=self._send('list_tabs').get('tabs',[])
                if len(tabs)!=1 or not tabs[0].get('url'):raise BridgeError('owned_tab_required_for_single_tab_mode','customer_action_required') from None
                self._send('find_tab',{'url':tabs[0]['url']})
            fallback=dict(args,newTab=False)
            result=self._send('navigate',fallback);self.navigation_mode='single_tab'
            return result
    def restore_attached_page(self):
        if self.attached and self.original_url:self._send('navigate',{'url':self.original_url,'newTab':False})
    def evaluate(self,code):
        result=self.call('evaluate',{'code':code})
        value=result.get('value',result)
        return json.loads(value) if isinstance(value,str) else value

def exact_douyin_profile(links,identity):
    matches=set()
    for link in links:
        url=urllib.parse.urlsplit(link.get('url',''))
        if url.scheme!='https' or url.hostname!='www.douyin.com' or not re.fullmatch(r'/user/[A-Za-z0-9_-]+',url.path): continue
        params=urllib.parse.parse_qs(url.query)
        try: search=json.loads(params.get('extra_params',['{}'])[0]).get('search_params',{})
        except (ValueError,AttributeError): continue
        if search.get('search_result_id')==identity:
            matches.add('https://www.douyin.com'+url.path)
    if len(matches)!=1: raise ValueError('ambiguous_or_missing_exact_user_id')
    return matches.pop()

PAGE_SCRIPT="""(()=>JSON.stringify({url:location.href,text:document.body.innerText.slice(0,6500),
viewport:{width:innerWidth,height:innerHeight,visibility:document.visibilityState},
videos:[...document.querySelectorAll('a[href]')].filter(a=>!a.closest('footer,[role="contentinfo"]')&&/\\/video\\//.test(a.href)).slice(0,24).map(a=>{
const image=[...a.querySelectorAll('img')].find(i=>i.complete&&i.naturalWidth>100),r=image?.getBoundingClientRect();
return {url:a.href,text:a.innerText.slice(0,150),loaded:!!image,box:r?{x:r.x,y:r.y,width:r.width,height:r.height}:null};})}))()"""

@contextmanager
def rendering(bridge):
    natural=getattr(bridge,'viewport_mode',None)=='natural' or getattr(bridge,'navigation_mode',None)=='single_tab'
    method='Emulation.setFocusEmulationEnabled' if natural else 'Emulation.setDeviceMetricsOverride'
    params={'enabled':True} if natural else {'width':1200,'height':900,'deviceScaleFactor':1,'mobile':False}
    applied=False
    try:
        bridge.call('cdp',{'method':method,'params':params});applied=True
        yield 'natural_focus_emulation' if natural else 'fixed_1200x900'
    finally:
        if applied:
            try:bridge.call('cdp',{'method':'Emulation.setFocusEmulationEnabled' if natural else 'Emulation.clearDeviceMetricsOverride','params':{'enabled':False} if natural else {}})
            except BridgeError as error:
                if hasattr(bridge,'cleanup_failures'):bridge.cleanup_failures.append(error.code)

def inspect_paint(file,data):
    """Conservative pixel warnings only; never grant visual acceptance."""
    from PIL import Image,ImageStat
    seen=set();warnings=[];regions=0
    with Image.open(file) as image:
        width,height=image.size;viewport=data.get('viewport',{})
        sx=width/max(1,viewport.get('width',width));sy=height/max(1,viewport.get('height',height))
        for item in data.get('videos',[]):
            box=item.get('box')
            if not isinstance(box,dict):continue
            rect=(max(0,int(box['x']*sx)),max(0,int(box['y']*sy)),min(width,int((box['x']+box['width'])*sx)),min(height,int((box['y']+box['height'])*sy)))
            if rect in seen or rect[2]-rect[0]<40 or rect[3]-rect[1]<30:continue
            seen.add(rect);regions+=1;crop=image.crop(rect).convert('RGB').resize((64,40))
            colors=crop.quantize(colors=16).getcolors();dominant=max(n for n,_ in colors)/2560
            spread=sum(ImageStat.Stat(crop).stddev)/3
            if dominant>.88 or spread<8:warnings.append('possible_placeholder_or_flat_cover')
    return {'actual_width_px':width,'actual_height_px':height,'thumbnail_regions_checked':regions,'paint_warnings':sorted(set(warnings)),'paint_review':'required','eligible_for_placement':False}

def page_ready(data,person):
    url=urllib.parse.urlsplit(data.get('url',''))
    correct=(url.hostname=='www.douyin.com' and url.path.startswith('/user/')) if person['platform']=='douyin' else (url.hostname=='space.bilibili.com' and url.path.startswith('/'+person['identity']+'/'))
    return correct and person['name'] in data.get('text','') and sum(v.get('loaded',False) for v in data.get('videos',[]))>=2

DOUYIN_SEARCH_SCRIPT = """(() => JSON.stringify({
    links: [...document.querySelectorAll('a[href]')]
      .filter(a => a.href.includes('/user/')).map(a => ({url:a.href})),
    login_wall: [...document.querySelectorAll('[role="dialog"],[aria-modal="true"]')]
      .some(el => el.getClientRects().length && /扫码登录|手机号登录|登录后.{0,12}(搜索|查看更多)/.test(el.innerText))
}))()"""

def capture(person,bridge,output):
    if person['platform']=='douyin':
        bridge.call('navigate',{'url':'https://www.douyin.com/search/'+urllib.parse.quote(person['name'])+'?type=user','newTab':True,'group_title':'达人素材采集'})
        url=None
        for attempt in range(1,13):
            search=bridge.evaluate(DOUYIN_SEARCH_SCRIPT)
            try:
                url=exact_douyin_profile(search['links'],person['identity'])
                break
            except ValueError:
                if search.get('login_wall') is True:
                    raise BridgeError('douyin_search_login_required','customer_action_required') from None
                if attempt<12:
                    time.sleep(.8)
        if not url:
            raise BridgeError('identity_not_resolved','identity_unverified')
    else:
        url='https://space.bilibili.com/'+person['identity']+'/upload/video'
    bridge.call('navigate',{'url':url,'newTab':person['platform']=='bilibili','group_title':'达人素材采集'})
    with rendering(bridge) as viewport_mode:
        data={}
        focus_applied=False
        try:
            for attempt in range(1,16):
                data=bridge.evaluate(PAGE_SCRIPT)
                if page_ready(data,person):
                    break
                if attempt==3 and viewport_mode=='fixed_1200x900' and data.get('viewport',{}).get('visibility')=='hidden':
                    bridge.call('cdp',{'method':'Emulation.setFocusEmulationEnabled','params':{'enabled':True}})
                    focus_applied=True
                if attempt<15:
                    time.sleep(.8)
            if not page_ready(data,person):
                error=BridgeError('profile_images_not_ready','technical_failed')
                error.diagnostics.update(stage='profile_render',attempts=attempt,loaded_covers=sum(bool(v.get('loaded')) for v in data.get('videos',[])))
                raise error
            stamp=dt.datetime.now(dt.timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')
            file=output/(person['key']+'-'+stamp+'.png')
            bridge.call('screenshot',{'format':'png','path':str(file)})
            if not file.is_file():
                raise BridgeError('screenshot_not_saved')
            from PIL import Image
            with Image.open(file) as im: im.verify()
            paint=inspect_paint(file,data)
        finally:
            if focus_applied:
                try:
                    bridge.call('cdp',{'method':'Emulation.setFocusEmulationEnabled','params':{'enabled':False}})
                except BridgeError as error:
                    bridge.cleanup_failures.append(error.code)
    record={'key':person['key'],'identity':person['identity'],'name':person['name'],'platform':person['platform'],'url':url,'observed_at':dt.datetime.now(dt.timezone.utc).isoformat(),'file':str(file),'sha256':hashlib.sha256(file.read_bytes()).hexdigest(),'status':'sourced','dom_ready':True,'visual_review':'pending','navigation_mode':getattr(bridge,'navigation_mode','multi_tab'),'viewport_mode':viewport_mode,'videos':data['videos'],**paint}
    record['background_focus_applied']=focus_applied
    if getattr(bridge,'cleanup_failures',[]):record.update(status='blocked',state='technical_failed',reason='render_state_restore_failed')
    file.with_suffix('.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8');return record

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--input',type=Path,required=True)
    args=parser.parse_args();job=json.loads(args.input.read_text(encoding='utf-8-sig'));validate_job(job)
    output=Path(job['output_directory']).resolve();output.mkdir(parents=True,exist_ok=True)
    bridge=Bridge(job['session'],job.get('bridge_address'),job.get('bridge_binary'),job.get('attached_tab_id'),job.get('viewport_mode'),job.get('host_browser_permission','unknown'));results=[]
    for person in job['creators']:
        try: results.append(capture(person,bridge,output))
        except BridgeError as error:
            results.append({'key':person['key'],'status':'blocked','state':error.state,'reason':error.code,'diagnostics':error.diagnostics})
        except Exception:
            results.append({'key':person['key'],'status':'blocked','state':'technical_failed','reason':'capture_failed_inspect_browser_state'})
    try:bridge.restore_attached_page()
    except BridgeError as error:
        results.append({'key':'borrowed-tab-restore','status':'blocked','state':error.state,'reason':'attached_page_restore_failed','diagnostics':error.diagnostics})
    (output/'capture-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps({'sourced':sum(r['status']=='sourced' for r in results),'blocked':sum(r['status']=='blocked' for r in results),'report':str(output/'capture-results.json')}))
    return 2 if any(r['status']=='blocked' for r in results) else 0

if __name__=='__main__': raise SystemExit(main())
