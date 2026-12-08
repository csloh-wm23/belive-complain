"""Headless real HTTP/UI proof of reviewed public-draft learning with fake transport.

All source cases, outcomes and model outputs are explicitly fictional. No native
model, platform request or public sending is permitted. Artifacts stay outside Git.
"""
import argparse
import copy
import json
import secrets
import sys
import tempfile
import threading
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from playwright.sync_api import sync_playwright, expect

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from belive.access import Access
from belive.ai import SupportAI
from belive.service import Service
from belive.settings import Settings
from belive import public_learning
from server import Tasks, make_handler
from test_public_learning import QUESTION, LESSON, TIP, REPLY


class FixtureAI(SupportAI):
    def __init__(self,home):
        super().__init__(Settings(llm_model='fixture-only',llm_api_key=''),home)
        self.calls=[]; self.hold_rebuild=False
        self.rebuild_entered=threading.Event(); self.release_rebuild=threading.Event()
    def readiness(self): return True
    def generate(self,role,instruction,context,examples):
        self.calls.append({'role':role,'context':copy.deepcopy(context)})
        if role=='Public Reply Preview Agent':
            if 'Supplied only' in context['title']:
                return {'reply':'I am sorry the corridor noise disturbed you. What would you like the support team to review next?'}
            if self.hold_rebuild and len(context.get('approved_learning',[]))<2:
                self.rebuild_entered.set()
                if not self.release_rebuild.wait(25): raise AssertionError('Browser did not release the held fixture draft')
                return {'reply':'I am sorry the repeated disturbance continued. Is it happening now?'}
            return {'reply':REPLY}
        if role=='Public Learning Review Agent':
            uses=[]
            if 'Supplied only' not in context['title']:
                for item in context['approved_learning']:
                    quote='Record the dates and approximate times' if item['kind']=='EXPERIENCE' else 'happening now'
                    uses.append({'id':item['id'],'quote':quote,
                        'reason':'The actual draft applies this reviewed request for current, specific report details.'})
            return dict(grounded=True,safe=True,uncertainty=False,unsupported_claims=[],uses=uses)
        raise AssertionError('Unexpected fixture role '+role)


def seed(service,name,source_id,status='HUMAN_REVIEW'):
    case=service.command('intake',dict(title='[TEST] '+name,
        description='Repeated late-night noise in the shared corridor keeps disturbing my sleep. How should I report it?',
        platform='FACEBOOK',source_id=source_id),secrets.token_hex(16))
    case.update(category='HOUSE_RULES',severity='MEDIUM',status=status,handoff=True,
        owner='Fictional QA staff',draft='Fictional checked source response.',
        analysis=dict(report_type='COMPLAINT',relevance='SUPPORT',severity='MEDIUM',uncertainty=False,
                      summary='Repeated corridor noise needs staff follow-up.'))
    if status=='CLOSED':case.update(closure_reason='STAFF_VERIFIED',verification='Scripted checked fictional outcome.')
    with service.store.connect() as db:service.store.put(db,'case',case)
    return case


def run(output):
    output=output.resolve()
    if output.is_relative_to(ROOT):raise ValueError('Keep private artifacts outside the worktree')
    output.mkdir(parents=True,exist_ok=True)
    report=dict(status='FAIL',fixture_only=True,real_model_calls=0,real_platform_requests=0,checks=[])
    def check(value,name):
        if not value:raise AssertionError(name)
        report['checks'].append(name)
    with tempfile.TemporaryDirectory(prefix='belive-learning-ui-') as directory, ExitStack() as stack:
        temp=Path(directory);settings=Settings(llm_model='fixture-only',llm_api_key='')
        ai=FixtureAI(temp/'memory')
        stack.enter_context(patch('belive.service.load_settings',return_value=settings))
        stack.enter_context(patch('belive.credentials.apply'))
        stack.enter_context(patch('belive.repository_memory.startup',return_value=None))
        stack.enter_context(patch('belive.public_diagnostics.prepare',return_value={
            'state':'NOT_APPLICABLE','details':{},'research_summary':'','sources':[]}))
        for boundary in ('belive.ai.native_request','belive.connectors.request_json',
                         'belive.public_replies.request_json','belive.google_replies.request_json'):
            stack.enter_context(patch(boundary,side_effect=AssertionError('External call forbidden in fixture QA')))
        stack.enter_context(patch('belive.public_replies.get_value',side_effect=lambda name,**kw:
            'v27.0' if name=='BELIVE_FACEBOOK_VERSION' else 'fixture-token-not-real'))
        service=Service(temp/'isolated.db',ai)
        Access(service).create(dict(username='fixture-operator',password='Isolated-fixture-password-123',name='Fictional UI QA'),bootstrap=True)
        source=seed(service,'Closed source for reviewed noise lesson','111_223','CLOSED')
        lesson=service.command('feedback',dict(id=source['id'],verdict='CORRECTED',publish_public=True,
            public_question=QUESTION,text=LESSON),secrets.token_hex(16))
        tip=dict(id='RLF-FIXTURE-PUBLIC',case_id=source['id'],question=QUESTION,tip=TIP,category='HOUSE_RULES',
            scope_condo=None,approved=True,status='APPROVED',sample_data=True,revision=1,at='2030-01-01',
            reply='Please describe your question again.',customer_feedback='I already said the noise is repeated. Please read my earlier message.',
            reason='The fictional earlier reply ignored details already supplied.',cause='COMMUNICATION',
            reaction='DISSATISFIED',tone='FRUSTRATED')
        with service.store.connect() as db:
            service.store.put(db,'reply_learning',tip)
            service.store.put(db,'source',dict(id='SRC-FACEBOOK',platform='FACEBOOK',resource='111/feed',authorised=True,enabled=True))
        main=seed(service,'Confirmed lesson application','111_222')
        supplied=seed(service,'Supplied only without observed use','111_224')
        for case in (main,supplied):service.prepare_public_preview(case['id'],case['revision'],'Fictional operator')
        tasks=Tasks(service)
        def pump():
            while not tasks.stop.wait(.15):tasks.public_drafts(backfill=True)
        worker=threading.Thread(target=pump,daemon=True);worker.start()
        server=ThreadingHTTPServer(('127.0.0.1',0),make_handler(service,tasks))
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base='http://127.0.0.1:'+str(server.server_port)
        errors=[];blocked=[];mutations=[]
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch(channel='chrome',headless=True,args=['--disable-background-networking'])
                context=browser.new_context(viewport={'width':1440,'height':1080})
                def network(route):
                    if route.request.url.startswith(base+'/'):route.continue_()
                    else:blocked.append(route.request.url);route.abort()
                context.route('**/*',network)
                page=context.new_page();page.on('pageerror',lambda e:errors.append(str(e)))
                page.on('request',lambda r:mutations.append(r.url) if r.method=='POST' else None)
                page.goto(base)
                page.locator('#authUsername').fill('fixture-operator')
                page.locator('#authPassword').fill('Isolated-fixture-password-123')
                page.locator('#authSubmit').click();expect(page.locator('#operatorApp')).to_be_visible()
                def open_case(case):
                    page.goto(base+'/?case='+case['id'])
                    expect(page.locator('#caseDialog')).to_be_visible()
                    expect(page.locator('#caseDetail')).to_contain_text(case['id'])
                open_case(main)
                expect(page.locator('#caseAssessment')).to_contain_text('Writing examples provided to the initial support reply: 0')
                expect(page.locator('#caseAssessment')).not_to_contain_text('Reviewed lessons provided to the reply agent')
                check(True,'Initial support-reply style count is labelled separately from public-draft learning')
                panel=page.locator('[data-public-learning]')
                expect(panel).to_contain_text('1 approved case lesson(s), 1 writing tip(s).')
                expect(panel).to_contain_text('2 matched item(s) were provided.')
                panel.locator('summary').click()
                expect(panel).to_contain_text(lesson['id']);expect(panel).to_contain_text(tip['id'])
                expect(panel.get_by_text('Record the dates and approximate times',exact=True)).to_be_visible()
                expect(panel).to_contain_text('SAMPLE / TEST')
                expect(page.locator('[data-send-public]')).to_be_enabled()
                check(True,'Public draft distinguishes two supplied items from one confirmed lesson and one confirmed tip, with exact quote evidence and SAMPLE labels')
                panel.screenshot(path=str(output/'01-public-learning-evidence.png'))
                panel.get_by_role('button',name='Open the source case',exact=True).first.click()
                expect(page.locator('#caseDetail')).to_contain_text(source['id'])
                expect(page.locator('#caseDetail')).to_contain_text('Teach future replies')
                check(True,'Confirmed lesson citation opens its actual completed source case')
                open_case(supplied)
                expect(page.locator('[data-public-learning]')).to_contain_text('0 approved case lesson(s), 0 writing tip(s).')
                expect(page.locator('[data-public-learning]')).to_contain_text('2 matched item(s) were provided.')
                expect(page.locator('[data-public-learning]')).to_contain_text('No reviewed lesson use was confirmed')
                page.locator('[data-public-learning]').screenshot(path=str(output/'02-provided-is-not-used.png'))
                check(True,'Supplying the same items does not fabricate a confirmed-use count')
                page.locator('#caseDialog').evaluate('(dialog)=>dialog.close()')
                page.locator('[data-view=memory]').click()
                row=page.locator('[data-reply-feedback="'+tip['id']+'"]')
                expect(row).to_contain_text('Current public drafts: 2 matched this tip, 1 confirmed using it.')
                expect(row).to_contain_text('Confirmed public replies using it: 0.')
                row.screenshot(path=str(output/'03-learning-counters-and-source-feedback.png'))
                check(True,'Self-learning distinguishes supplied draft count, confirmed draft use and zero posted replies')
                ai.hold_rebuild=True
                open_case(source)
                page.locator('[data-feedback="REJECTED"]').click()
                open_case(main)
                expect(page.locator('[data-send-public]')).to_be_disabled()
                expect(page.locator('#publicReplyText')).to_have_count(0)
                check(ai.rebuild_entered.wait(6),'Revocation automatically queues a fresh draft without pressing Rewrite')
                expect(page.locator('#caseDetail')).to_contain_text('Earlier saved draft')
                public_section=page.locator('#caseDetail section').filter(has=page.locator('[data-send-public]'))
                public_section.scroll_into_view_if_needed()
                public_section.screenshot(path=str(output/'04-revoked-lesson-stale-draft.png'))
                check(True,'Withdrawn lesson invalidates the saved draft and disables sending while automatic rebuild runs')
                ai.release_rebuild.set()
                expect(page.locator('#publicReplyText')).to_be_visible(timeout=15000)
                expect(page.locator('[data-public-learning]')).to_contain_text('0 approved case lesson(s), 1 writing tip(s).')
                expect(page.locator('[data-public-learning]')).to_contain_text('1 matched item(s) were provided.')
                expect(page.locator('[data-send-public]')).to_be_enabled()
                page.locator('[data-public-learning]').screenshot(path=str(output/'05-current-draft-after-withdrawal.png'))
                check(True,'Rebuilt draft excludes the revoked source and retains only the still-approved tip')
                check(not any('/api/public-reply' in url for url in mutations),'No public Send request occurred')
                check(not errors,'No browser JavaScript errors')
                check(not blocked,'Browser contacted isolated localhost only')
                context.close();browser.close()
            with service.store.connect() as db:
                current=service.store.get(db,'case',main['id'])
                check(public_learning.current(service,db,current),'Final saved preview is current against fresh approved records')
                check(service.store.all(db,'public_reply_attempt')==[],'No publisher attempt or receipt was fabricated')
            report.update(status='PASS',ai_roles=[x['role'] for x in ai.calls],javascript_errors=errors,
                external_requests_blocked=blocked,case_ids={'main':main['id'],'supplied_only':supplied['id'],'source':source['id']})
        finally:
            ai.release_rebuild.set();tasks.stop.set();worker.join(3)
            server.shutdown();server.server_close();thread.join(5)
    (output/'results.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    return report


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT.parent/'qa-public-learning')
    args=parser.parse_args()
    try:result=run(args.output_dir)
    except Exception as error:
        args.output_dir.mkdir(parents=True,exist_ok=True)
        result={'status':'FAIL','fixture_only':True,'error':str(error)}
        (args.output_dir/'results.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
        print(json.dumps(result));raise SystemExit(1)
    print(json.dumps({'status':result['status'],'checks':len(result['checks']),'output':str(args.output_dir.resolve())}))
