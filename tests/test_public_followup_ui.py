"""Exercise the case dialog and click handlers in Node without live accounts or network access."""
import shutil
import subprocess
import unittest
from pathlib import Path


APP = Path(__file__).resolve().parents[1] / 'assets' / 'app.js'

HARNESS = r"""
const vm=require('node:vm'),fs=require('node:fs'),assert=require('node:assert/strict');
const handlers=[], calls=[], fields={};
function field(){return {value:'',closest:()=>({}),addEventListener(){},insertAdjacentHTML(){}};}
fields.sourceForm={...field(),elements:{platform:field(),resource:field(),lookback_days:field()}};
const ctx=vm.createContext({
    document:{
        querySelector:field,querySelectorAll:()=>[],getElementById:id=>fields[id]??=field(),
        addEventListener(type,fn){if(type==='click')handlers.push(fn);}
    },
    window:{addEventListener(){}},setInterval(){},fetch(){return new Promise(()=>{});}
});
vm.runInContext(fs.readFileSync(process.argv[2],'utf8'),ctx);
const c=ctx.c={
    id:'BL-FIXTURE',title:'Shared washer',description:'The washer is broken.',source_versions:[1],
    platform:'FACEBOOK',entrypoint:'PUBLIC_SOURCE',severity:'MEDIUM',category:'MAINTENANCE',
    status:'FOLLOW_UP',staff_followup:true,owner:'Fixture',handoff:true,automation_paused:true,
    public_followup_assessment_pending:true,revision:5,
    analysis:{report_type:'COMPLAINT',relevance:'SUPPORT',uncertainty:false},
    public_posting:{ready:true},public_reply_preview:{source_version:1,text:'Earlier draft'},
    public_reply_job:{status:'STALE',error:'Old draft needs review.'}
};
const state=vm.runInContext('selected=c.id;data.cases=[c];data.reports.categories={};data.jobs=[];data',ctx);
ctx.run=async (route,payload)=>{
    calls.push(route);
    assert.equal(payload.id,c.id);
    if(route==='public_followup'){
        c.public_followup_assessment_pending=true;
        return {revision:++c.revision};
    }
    if(route==='analyse')state.tasks=['ai-'+c.id];
    return {};
};
function render(){ctx.renderDetail();return fields.caseDetail.innerHTML;}
async function click(dataset){
    const button={dataset,hasAttribute:key=>key==='data-add-followup'&&'addFollowup' in dataset};
    for(const handle of handlers)await handle({target:{closest:()=>button}});
    assert.notEqual(fields.notice?.className,'error',fields.notice?.textContent);
}
(async()=>{
"""


@unittest.skipUnless(shutil.which('node'), 'Node.js is required for JavaScript checks')
class PublicFollowupUITests(unittest.TestCase):
    def check_ui(self, body):
        script = HARNESS + body + '\n})().catch(error=>{console.error(error);process.exitCode=1;});'
        result = subprocess.run(['node', '-', str(APP)], input=script,
                                capture_output=True, encoding="utf-8", timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_only_an_admin_can_confirm_automatic_public_posting_for_a_saved_source(self):
        self.check_ui(r"""
const src={id:'SRC-1',platform:'FACEBOOK',resource:'123/feed',authorised:true,enabled:true};
state.sources=[src];
state.operator={role:'SUPPORT'};
assert.doesNotMatch(ctx.simpleSourceSetting(src),/data-auto-simple/);
state.operator.role='ADMIN';
const markup=ctx.simpleSourceSetting(src);
assert.match(markup,/data-auto-simple="SRC-1"/);
assert.match(markup,/data-auto-consent hidden/);
assert.match(markup,/Confirm automatic posting/);
assert.doesNotMatch(markup,/ checked/);
assert.equal(ctx.simpleSourceSetting({...src,enabled:false}),'');
const callsSent=[];
ctx.run=async (route,payload)=>callsSent.push([route,payload]);
const btn={dataset:{enableSimple:src.id},closest:()=>({querySelector:()=>({checked:true})}),hasAttribute:()=>false};
for(const fn of handlers)await fn({target:{closest:()=>btn}});
assert.equal(callsSent.length,1);
const [route,payload]=callsSent[0];
assert.equal(route,'source');
assert.equal(payload.id,src.id);
assert.equal(payload.resource,src.resource);
assert.equal(payload.auto_reply_simple,true);
assert.equal(payload.confirm_auto_reply,true);
""")

    def test_automatic_delivery_shows_actual_reply_and_preserves_later_manual_followup(self):
        self.check_ui(r"""
Object.assign(c,{status:'AWAITING_CONTACT',severity:'LOW',public_followup_assessment_pending:false,
    public_preview_current:true,public_reply_job:{status:'COMPLETE'},public_reply:{
        automatic:true,status:'POSTED',text:'Approved answer <only>',detail:'Platform confirmed.'}});
let html=render();
assert.match(html,/Automatic SIMPLE reply · POSTED/);
assert.match(html,/Approved answer &lt;only&gt;/);
assert.doesNotMatch(html,/data-send-public|id="publicReplyText"|Earlier draft/);
c.public_followups=[{text:'I still need help.'}];
html=render();
assert.match(html,/data-send-public/);
assert.match(html,/Approved answer &lt;only&gt;/);
c.public_reply.status='FAILED';
html=render();
assert.match(html,/Automatic SIMPLE reply · FAILED/);
assert.doesNotMatch(html,/Approved answer &lt;only&gt;/);
""")

    def test_paused_and_failed_updates_have_one_check_even_for_urgent_staff_cases(self):
        self.check_ui(r"""
for(const severity of ['MEDIUM','HIGH','CRITICAL']){
    c.severity=severity;
    for(const paused of [true,false]){
        c.automation_paused=paused;
        c.public_followup_assessment=paused?{}:{status:'FAILED',error:'Assessment failed.'};
        const html=render();
        assert.match(html,/data-analyse="BL-FIXTURE">Check latest reply/);
        assert.equal((html.match(/data-analyse=/g)||[]).length,1);
        assert.match(html,/data-send-public="BL-FIXTURE" disabled/);
        assert.doesNotMatch(html,/id="publicReplyText"|Retry draft|Your reply is queued/);
        if(severity!=='MEDIUM')assert.match(html,/skips troubleshooting/);
    }
}
await click({analyse:c.id});
assert.deepEqual(calls,['analyse']);
assert.doesNotMatch(render(),/data-analyse=/);
assert.ok(ctx.assessmentPending(c));
""")

    def test_manual_answer_requests_one_check_only_when_paused(self):
        self.check_ui(r"""
for(const paused of [true,false]){
    c.automation_paused=paused;
    c.public_followup_assessment_pending=false;
    state.tasks=[];
    calls.length=0;
    assert.match(render(),/data-add-followup data-public-preview=/);
    ctx.document.getElementById('publicFollowupText').value='The machine still stops at the same point.';
    await click({publicPreview:c.id,addFollowup:''});
    assert.deepEqual(calls,paused?['public_followup','analyse']:['public_followup']);
    assert.equal(c.automation_paused,paused);
    assert.ok(ctx.assessmentPending(c));
    assert.match(fields.notice.textContent,/Nothing was posted/);
}
""")

    def test_terminal_and_ordinary_priority_cases_cannot_trigger_followup_check(self):
        self.check_ui(r"""
for(const status of ['CLOSED','VERIFIED','ANSWERED','SKIPPED']){
    c.status=status;
    assert.doesNotMatch(render(),/data-analyse=/);
    assert.ok(!ctx.assessmentPending(c));
}
c.status='IN_PROGRESS';
c.severity='HIGH';
c.public_followup_assessment_pending=false;
assert.doesNotMatch(render(),/data-analyse=/);
assert.deepEqual(calls,[]);
""")

    def test_partial_comment_scan_shows_saved_results_and_review_warning(self):
        self.check_ui(r"""
const source={id:'SRC-FIXTURE',platform:'FACEBOOK',resource:'100/feed',enabled:true,
    last_scan:'2026-12-17T00:00:00Z',last_new_count:2,last_updated_count:4,last_followup_count:3,
    status:'PARTIAL',error:'PUBLIC_SOURCE_EDIT_REVIEW_REQUIRED'};
state.sources=[source];
ctx.renderDiscoveries();
const summary=fields.scanResults.innerHTML;
assert.match(summary,/2 new cases/);
assert.match(summary,/4 updated cases/);
assert.match(summary,/3 customer replies/);
assert.match(summary,/edited comment could not be matched safely/);
assert.match(summary,/Source evidence and activity/);
assert.doesNotMatch(summary,/Platform read failed/);
source.status='FAILED';
source.error='CONNECTOR_READ_FAILED';
ctx.renderDiscoveries();
assert.match(fields.scanResults.innerHTML,/Platform read failed/);
assert.doesNotMatch(fields.scanResults.innerHTML,/2 new cases|edited comment/);
""")
