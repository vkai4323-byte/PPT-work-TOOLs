import { test } from 'node:test';
import { execFileSync } from 'node:child_process';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const python = process.env.PYTHON_BIN || (process.platform === 'win32' ? 'python' : 'python3');
const fixture = `
import hashlib,io,json,sys,tempfile,types
from pathlib import Path
from PIL import Image
sys.path.insert(0,str(Path(sys.argv[1])/'modules/generation'))
import reference_inputs as inputs
import reference_run as runner
temporary=tempfile.TemporaryDirectory()
directory=Path(temporary.name)
reference_file=directory/'reference.png'
Image.new('RGB',(32,32),'green').save(reference_file)
reference_bytes=reference_file.read_bytes()
reference_hash=hashlib.sha256(reference_bytes).hexdigest()
plan={
 'job_id':'reference-fixture','slot_id':'slot','slide_id':'slide',
 'mode':'reference_single_sample','generation_rules_version':4,
 'title_render_mode':'provider_pixels','title_text':'fixture title',
 'identity_target':'offline fixture','preflight_review':'passed',
 'provider_config_sha256':'a'*64,
 'provider_params':{'model':'gpt-image-2','prompt':'fixture title','size':'2048x1152','n':1,'quality':'medium','output_format':'png','background':'opaque'},
 'references':[{'file':str(reference_file),'sha256':reference_hash,'role':'character_identity','source':'offline-fixture','actual_review':'fixture assertion only','review_status':'passed'}]
}
plan_hash=inputs.validate_reference_plan(plan)
approval={
 'approved_by_user':True,'authorized_plan_hashes':[plan_hash],'scope':'reference_single_sample',
 'billing_pool':'personal','authorization_id':'offline-only','customer_confirmation':'offline fixture only',
 'authorized_actions':['upload_references','submit_one_image'],'fee_uncertainty_acknowledged':True
}
`;

function run(source) {
  execFileSync(python, ['-c', fixture + source, root], {
    stdio: 'pipe',
    encoding: 'utf8',
    env: { ...process.env, PYTHONDONTWRITEBYTECODE: '1' },
  });
}

test('Reference plans require identity pixels and cannot reuse six-image authorization', () => {
  run(`
assert inputs.authorize_reference(plan,approval)==plan_hash
for replacement in [
 dict(approval,scope='customer_acceptance_six_covers'),
 dict(approval,authorized_plan_hashes=[plan_hash]*6),
 dict(approval,approved_by_user=False),
 dict(approval,fee_uncertainty_acknowledged=False),
]:
 try: inputs.authorize_reference(plan,replacement)
 except ValueError: pass
 else: raise AssertionError('invalid approval accepted')
changed=json.loads(json.dumps(plan))
changed['provider_params']['images']=['local-file.png']
try: inputs.validate_reference_plan(changed)
except ValueError: pass
else: raise AssertionError('caller supplied image association accepted')
reference_file.write_bytes(reference_bytes+b'changed')
try: inputs.validate_reference_plan(plan)
except ValueError: pass
else: raise AssertionError('changed reference accepted')
`);
});

test('Multipart sends actual image bytes and only accepts documented service image paths', () => {
  run(`
captures=[]
class Reply(io.BytesIO):
 def __enter__(self):return self
 def __exit__(self,*arguments):self.close()
class Opener:
 def open(self,request,timeout):
  captures.append(request)
  return Reply(json.dumps({'code':0,'data':{'path':'static/image/fixture/reference.png','media_type':'image','image_id':'fixture-image'}}).encode())
inputs.urllib.request.build_opener=lambda *arguments:Opener()
base=types.SimpleNamespace(
 config={'base_url':'https://provider.invalid'},
 auth=lambda:('offline-key','offline-secret'),
 client=types.SimpleNamespace(signed_token=lambda *arguments:'offline-placeholder',SameOriginRedirect=lambda:None),
 download=lambda path:reference_bytes
)
transport=inputs.ReferenceTransport(base,'/documented/upload')
association=transport.upload(plan['references'][0])
assert len(captures)==1 and captures[0].method=='POST'
body=captures[0].data
assert reference_bytes in body
assert b'name="version"\\r\\n\\r\\nv2' in body
assert b'name="with_ext"\\r\\n\\r\\ntrue' in body
assert b'name="file"; filename="reference.png"' in body
verified=transport.verify_uploaded_pixels(plan['references'][0],association)
params=inputs.materialize(plan,[verified])
assert params['images']==['static/image/fixture/reference.png']
for path in ['https://other.invalid/file.png','static/image/../file.png','static/audio/file.mp3','C:/file.png','static/image/file.png?signature=fixture']:
 try:inputs.verified_association({'code':0,'data':{'path':path}})
 except ValueError:pass
 else:raise AssertionError('unsafe image association accepted')
`);
});

test('Reference journal uploads once, submits once, resumes reads and preserves original PNG', () => {
  run(`
counts={'upload':0,'submit':0}
output_stream=io.BytesIO()
Image.new('RGB',(2048,1152),'blue').save(output_stream,format='PNG')
output_bytes=output_stream.getvalue()
class Provider:
 def upload(self,reference):
  counts['upload']+=1
  return {'path':'static/image/fixture/reference.png'}
 def verify_uploaded_pixels(self,reference,association):
  return dict(association,source_sha256=reference_hash,download_verified=True)
 def submit(self,params):
  counts['submit']+=1
  assert params['images']==['static/image/fixture/reference.png']
  return 'fixture-parent'
 def status(self,task):
  return {'task_id':task,'provider_child_task_id':task+':0','status':'success','usage':{'credits':1,'status':'done'},'output':{'images':['static/image/fixture/output.png']}}
 def download(self,path):return output_bytes
factory=lambda:Provider()
job=directory/'jobs'
for action in ['upload','upload','submit','status','download','download']:
 record=runner.execute(action,plan,{},plan_hash,approval,job,factory)
assert counts=={'upload':1,'submit':1}
assert record['actual_pixels']==[2048,1152] and record['visual_review']=='pending'
assert (job/'provider-original.png').read_bytes()==output_bytes
assert record['provider_status']['provider_child_task_id']=='fixture-parent:0'
def forbidden():raise AssertionError('downloaded task unnecessarily queried')
assert runner.execute('status',plan,{},plan_hash,approval,job,forbidden)==record
try:runner.execute('submit',plan,{},plan_hash,approval,job,factory)
except ValueError:pass
else:raise AssertionError('duplicate paid submission accepted')
assert counts['submit']==1
`);
});

test('Uncertain uploads and writes are non-retriable, but confirmed upload verification can resume', () => {
  run(`
counts={'upload':0,'submit':0,'verify':0}
class Provider:
 def upload(self,reference):
  counts['upload']+=1
  return {'path':'static/image/fixture/reference.png'}
 def verify_uploaded_pixels(self,reference,association):
  counts['verify']+=1
  if counts['verify']==1:raise ValueError('offline verification failure')
  return dict(association,source_sha256=reference_hash,download_verified=True)
 def submit(self,params):
  counts['submit']+=1
  raise TimeoutError('offline uncertain submission')
factory=lambda:Provider()
job=directory/'jobs'
try:runner.execute('upload',plan,{},plan_hash,approval,job,factory)
except ValueError:pass
else:raise AssertionError('verification failure hidden')
try:runner.execute('upload',plan,{},plan_hash,approval,job,factory)
except ValueError:pass
else:raise AssertionError('uncertain upload resent')
runner.execute('verify',plan,{},plan_hash,approval,job,factory)
assert counts['upload']==1
try:runner.execute('submit',plan,{},plan_hash,approval,job,factory)
except TimeoutError:pass
else:raise AssertionError('write failure hidden')
try:runner.execute('submit',plan,{},plan_hash,approval,job,factory)
except ValueError:pass
else:raise AssertionError('uncertain paid write resent')
assert counts['submit']==1
assert not (job/'writer.lock').exists()
`);
});

test('Failed provider initialization leaves no false uncertain-upload receipt', () => {
  run(`
def blocked_initialization():
 raise PermissionError('offline initialization blocked')
job=directory/'jobs'
try:runner.execute('upload',plan,{},plan_hash,approval,job,blocked_initialization)
except PermissionError:pass
else:raise AssertionError('initialization failure hidden')
assert not (job/'reference-job.json').exists()
assert not (job/'writer.lock').exists()
`);
});

test('Public reference capability rejects zero and multiple references', () => {
  run(`
for references in [[],plan['references']*2,plan['references']*3]:
 changed=dict(plan,references=references)
 try:inputs.validate_reference_plan(changed)
 except ValueError as error:assert str(error)=='only_verified_single_reference_supported'
 else:raise AssertionError('unsupported reference count accepted')
`);
});

test('Provider failure and cancellation stay terminal and CLI exits nonzero', () => {
  run(`
import subprocess
config={'upload_path':'/api/v1/files','document_source':'https://provider.invalid/docs','document_read_date':'2026-11-04','upload_billing_status':'unknown'}
config_file=directory/'config.json'
config_file.write_text(json.dumps(config))
plan['provider_config_sha256']=hashlib.sha256(config_file.read_bytes()).hexdigest()
plan_hash=inputs.validate_reference_plan(plan)
plan_file=directory/'plan.json'
plan_file.write_text(json.dumps(plan))
for status,expected in runner.TERMINAL_FAILURES.items():
 job=directory/status/plan['job_id']
 job.mkdir(parents=True)
 receipt={'state':'pending','request_hash':plan_hash,'provider_task_id':'fixture-task'}
 (job/'reference-job.json').write_text(json.dumps(receipt))
 class Provider:
  def status(self,task):return {'task_id':task,'status':status,'output':{}}
 result=runner.execute('status',plan,config,plan_hash,{},job,lambda:Provider())
 assert result['state']==expected and result['provider_status']['status']==status
 def forbidden():raise AssertionError('terminal task queried again')
 assert runner.execute('status',plan,config,plan_hash,{},job,forbidden)==result
 completed=subprocess.run([sys.executable,str(Path(sys.argv[1])/'modules/generation/reference_run.py'),'status','--plan',str(plan_file),'--provider-config',str(config_file),'--jobs-root',str(job.parent),'--runtime-root',str(directory/'absent-runtime'),'--execute-authorized'],capture_output=True,text=True)
 assert completed.returncode==3,(completed.returncode,completed.stdout,completed.stderr)
 assert json.loads(completed.stdout)['state']==expected
completed=subprocess.run([sys.executable,str(Path(sys.argv[1])/'modules/generation/reference_run.py'),'check','--plan',str(plan_file),'--provider-config',str(config_file)],capture_output=True,text=True)
assert completed.returncode==0
config_file.write_text('{}')
completed=subprocess.run([sys.executable,str(Path(sys.argv[1])/'modules/generation/reference_run.py'),'check','--plan',str(plan_file),'--provider-config',str(config_file)],capture_output=True,text=True)
assert completed.returncode==2 and 'blocked_or_failed' in completed.stdout
`);
});

test('Unrecognized provider status is retained without declaring pending or success', () => {
  run(`
job=directory/'unknown'
job.mkdir()
(job/'reference-job.json').write_text(json.dumps({'state':'pending','request_hash':plan_hash,'provider_task_id':'fixture-task'}))
class Provider:
 def status(self,task):return {'task_id':task,'status':'future-status','output':{}}
result=runner.execute('status',plan,{},plan_hash,{},job,lambda:Provider())
assert result['state']=='provider_status_unknown'
assert result['provider_status']['status']=='future-status'
assert runner.exit_code(result)==4
`);
});
