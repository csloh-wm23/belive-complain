// Execute the real UI renderer against a minimal DOM; no browser or network.
import fs from 'node:fs';
import vm from 'node:vm';
import assert from 'node:assert/strict';
const nodes=new Map(),listeners={};
const element=()=>({dataset:{},innerHTML:'',textContent:'',value:'WAITING',addEventListener(){},querySelector(){return {};},insertBefore(){},prepend(){}});
const document={activeElement:null,createElement:element,querySelector:()=>element(),getElementById:id=>{if(!nodes.has(id))nodes.set(id,element());return nodes.get(id);}};
const context=vm.createContext({document,window:{addEventListener:(name,fn)=>listeners[name]=fn},console,Date,Map,JSON});
vm.runInContext(fs.readFileSync('assets/whatsapp-staff-ui.js','utf8'),context);
const status={cases:[{id:'OLD',status:'CLOSED'},{id:'NEW',status:'FOLLOW_UP'}],whatsapp:{threads:[{
 id:'THREAD',label:'Fictional demo',case_id:'NEW',outgoing:[],messages:[],request_originals:[{id:'ORIGIN',text:'Where do I register?'}],
 staff_requests:[{id:'REQ',case_id:'OLD',status:'CLOSED',origin_message_id:'ORIGIN',closure_reason:'TEST_COMPLETED',closure_note:'Fictional test finished.',guidance:'Register at the demo desk. <script>unsafe</script>',guidance_at:'2026-12-21T00:00:00Z',verified_by:'Demo staff'}]
}]}};
listeners['belive:status']({detail:status});
assert.match(nodes.get('staffHelpCounts').textContent,/0 waiting.*0 in progress.*1 finished/);
assert.doesNotMatch(nodes.get('staffHelpCards').innerHTML,/Register at the demo desk/);
nodes.get('staffHelpFilter').value='CLOSED';listeners['belive:status']({detail:status});
const rendered=nodes.get('staffHelpCards').innerHTML;
assert.match(rendered,/Verified staff instructions/);assert.match(rendered,/Where do I register/);
assert.match(rendered,/Register at the demo desk/);assert.match(rendered,/Source case: OLD/);
assert.match(rendered,/&lt;script&gt;unsafe&lt;\/script&gt;/);assert.doesNotMatch(rendered,/<form/);
status.whatsapp.threads[0].staff_requests[0].closure_reason='OPERATOR_ARCHIVED';listeners['belive:status']({detail:status});
assert.match(nodes.get('staffHelpCards').innerHTML,/Archived · resolution not confirmed/);
assert.doesNotMatch(nodes.get('staffHelpCards').innerHTML,/Verified resolved/);
console.log('PASS: finished history, original message, staff guidance, active counts, escaping and archive label; no browser opened.');
