import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import {spawn,execFile} from 'node:child_process';
import {promisify} from 'node:util';
import {pathToFileURL} from 'node:url';
const execute=promisify(execFile);
const scrub=text=>String(text).replace(/(Authorization|Cookie|Set-Cookie)\s*[:=][^\r\n]*/gi,'$1: [redacted]').replace(/(https?:\/\/)[^\s/@]+:[^\s/@]+@/g,'$1[redacted]@');
function atomic(file,value){fs.mkdirSync(path.dirname(file),{recursive:true});const temp=file+'.'+crypto.randomUUID()+'.tmp';fs.writeFileSync(temp,JSON.stringify(value,null,2));fs.renameSync(temp,file);}

async function stopOwnedChild(child){
 if(!Number.isInteger(child.pid)||child.exitCode!==null)return;
 if(process.platform==='win32'){
  // Only the PID returned by our spawn call, plus its descendants. Never kill by name.
  try{await execute('taskkill',['/PID',String(child.pid),'/T','/F'],{windowsHide:true,timeout:10000});}catch(error){if(child.exitCode===null)throw error;}
 }else child.kill('SIGTERM');
}

export function supervise({command,args=[],cwd,env=process.env,timeoutMs=900000,stallMs=180000,pollMs=5000,progress=()=>'',logFile,onState=()=>{}}){
 return new Promise((resolve,reject)=>{
  const child=spawn(command,args,{cwd,env,windowsHide:true,stdio:['ignore','pipe','pipe']});
  let settled=false,lastActivity=Date.now(),lastProgress='',timer;const started=Date.now();
  const state=(phase,extra={})=>onState({phase,owned_pid:child.pid,elapsed_ms:Date.now()-started,...extra});
  const output=data=>{lastActivity=Date.now();if(logFile)fs.appendFileSync(logFile,scrub(data.toString()));};
  child.stdout.on('data',output);child.stderr.on('data',output);
  const fail=async reason=>{
   if(settled)return;settled=true;clearInterval(timer);state('failed',{reason});
   try{await stopOwnedChild(child);}catch{reason+=':owned_process_cleanup_failed';state('failed',{reason});}
   reject(Object.assign(new Error(reason),{code:reason,ownedPid:child.pid}));
  };
  child.on('error',error=>{if(settled)return;settled=true;clearInterval(timer);state('failed',{reason:'spawn_failed'});reject(error);});
  child.on('close',code=>{if(settled)return;settled=true;clearInterval(timer);state(code===0?'completed':'failed',{exit_code:code});code===0?resolve({pid:child.pid,exitCode:code}):reject(Object.assign(new Error('browser_installer_failed'),{code:'browser_installer_failed'}));});
  state('running');
  timer=setInterval(()=>{
   if(settled)return;
   let current='';try{current=String(progress());}catch{}
   if(current!==lastProgress){lastProgress=current;lastActivity=Date.now();}
   const now=Date.now();
   if(now-started>timeoutMs){void fail('browser_install_overall_timeout');return;}
   if(now-lastActivity>stallMs){void fail('browser_install_no_progress');return;}
   state('running',{last_progress_ms_ago:now-lastActivity});
  },pollMs);
 });
}

function directoryProgress(root){
 let count=0,bytes=0,modified=0;const stack=[root];
 while(stack.length&&count<20000){
  const directory=stack.pop();if(!fs.existsSync(directory))continue;
  for(const entry of fs.readdirSync(directory,{withFileTypes:true})){
   if(entry.isSymbolicLink())continue;const file=path.join(directory,entry.name);count++;
   if(entry.isDirectory())stack.push(file);else if(entry.isFile()){const stat=fs.statSync(file);bytes+=stat.size;modified=Math.max(modified,stat.mtimeMs);}
  }
 }
 return `${count}:${bytes}:${modified}`;
}

export async function installBrowser({runtimeRoot,requestedCache,reportFile,timeoutMs=900000,stallMs=180000}){
 if(![runtimeRoot,requestedCache,reportFile].every(path.isAbsolute))throw new Error('Absolute browser installation paths required');
 const attempts=path.join(runtimeRoot,'browser-install-attempts');
 const previous=fs.existsSync(reportFile)?JSON.parse(fs.readFileSync(reportFile,'utf8')):null;
 const candidates=[requestedCache];
 if(previous?.state==='ready'&&previous.requested_cache===requestedCache&&path.dirname(previous.browser_cache)===attempts)candidates.push(previous.browser_cache);
 async function usable(cache){
  if(!fs.existsSync(cache))return false;
  const log=path.join(runtimeRoot,'browser-cache-probe.log');
  try{
   await supervise({command:process.execPath,args:['-e',"const {chromium}=require('playwright'); chromium.launch({headless:true}).then(async b=>{await b.close()}).catch(()=>process.exit(2));"],cwd:runtimeRoot,env:{...process.env,PLAYWRIGHT_BROWSERS_PATH:cache},timeoutMs:20000,stallMs:20000,pollMs:1000,logFile:log});return true;
  }catch{return false;}
 }
 for(const candidate of candidates)if(await usable(candidate)){
  const result={state:'ready',browser_cache:candidate,requested_cache:requestedCache,reused:true,validation:'actual_headless_launch_passed'};atomic(reportFile,result);return result;
 }
 // Preserve incomplete/shared caches. Install into a new owned attempt directory.
 const cache=path.join(attempts,crypto.randomUUID());fs.mkdirSync(cache,{recursive:true});
 const log=path.join(runtimeRoot,'browser-install-'+path.basename(cache)+'.log');
 const base={requested_cache:requestedCache,browser_cache:cache,log_file:log,reused:false,shared_cache_retained:true};
 try{
  await supervise({command:process.execPath,args:[path.join(runtimeRoot,'node_modules/playwright/cli.js'),'install','chromium'],cwd:runtimeRoot,env:{...process.env,PLAYWRIGHT_BROWSERS_PATH:cache},timeoutMs,stallMs,progress:()=>directoryProgress(cache),logFile:log,onState:state=>atomic(reportFile,{...base,state:'installing',...state})});
  if(!await usable(cache))throw new Error('browser_launch_after_install_failed');
  const result={...base,state:'ready',validation:'actual_headless_launch_passed'};atomic(reportFile,result);return result;
 }catch(error){atomic(reportFile,{...base,state:'technical_failed',reason:error.code||'browser_install_failed',partial_cache_retained:true,next:'codex_inspect_log_and_retry_new_attempt_no_shared_process_restart'});throw error;}
}

if(process.argv[1]&&import.meta.url===pathToFileURL(path.resolve(process.argv[1])).href){
 const args=process.argv.slice(2),get=key=>args[args.indexOf(key)+1];
 try{const result=await installBrowser({runtimeRoot:path.resolve(get('--runtime-root')),requestedCache:path.resolve(get('--cache')),reportFile:path.resolve(get('--report'))});console.log(JSON.stringify(result));}
 catch(error){console.log(JSON.stringify({state:'technical_failed',reason:error.code||error.message,report:get('--report')}));process.exitCode=2;}
}
