import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {spawn} from 'node:child_process';
import {supervise} from '../tools/install-chromium.mjs';

test('stalled owned installer is stopped without killing an unrelated process',async()=>{
 const sentinel=spawn(process.execPath,['-e','setInterval(()=>{},1000)'],{windowsHide:true,stdio:'ignore'});
 const states=[];
 try{
  await assert.rejects(supervise({command:process.execPath,args:['-e','setInterval(()=>{},1000)'],timeoutMs:5000,stallMs:600,pollMs:30,onState:state=>states.push(state)}),/no_progress/);
  assert.equal(sentinel.exitCode,null);assert.doesNotThrow(()=>process.kill(sentinel.pid,0));
  assert.equal(states.at(-1).phase,'failed');assert.notEqual(states.at(-1).owned_pid,sentinel.pid);
 }finally{sentinel.kill();}
});

test('overall deadline still applies when installer keeps reporting progress',async()=>{
 await assert.rejects(supervise({command:process.execPath,args:['-e',"setInterval(()=>process.stdout.write('.'),30)"],timeoutMs:900,stallMs:4000,pollMs:30}),/overall_timeout/);
});

test('unzip file progress prevents a false no-output stall and files are retained',async()=>{
 const directory=fs.mkdtempSync(path.join(os.tmpdir(),'workbench-extract-progress-'));
 const file=path.join(directory,'partial.bin');let heartbeat;
 heartbeat=setInterval(()=>fs.appendFileSync(file,'x'),70);
 try{
  const result=await supervise({command:process.execPath,args:['-e','setTimeout(()=>process.exit(0),1400)'],timeoutMs:5000,stallMs:500,pollMs:50,progress:()=>fs.existsSync(file)?fs.statSync(file).size:0});
  assert.equal(result.exitCode,0);assert.ok(fs.statSync(file).size>5);
 }finally{clearInterval(heartbeat);}
});
