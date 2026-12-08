"""Opt-in native public learning proof in isolated, explicitly fictional cases.

Only the configured native model is contacted. Platform reads and writes are
blocked; the historical posted-reply fixture is labelled simulated transport.
No active customer rows or API credentials are copied to the test database.
"""
import argparse
import json
from pathlib import Path
import secrets
import sys
from datetime import datetime, timedelta, timezone
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

QUESTION = ('There is repeated late-night noise in the shared corridor. '
            'I have reported it twice and do not want to confront the neighbours. '
            'How should I document the disturbance?')
LESSON = ('For repeated late-night noise, record the dates and approximate times, '
          'the affected shared area, and whether it is happening now. Describe '
          'what you observed without neighbours\' names or private details. '
          'Avoid confrontation. These observations help staff review the report; '
          'do not promise enforcement, penalties or a completed action.')
ACTOR = 'Fictional completion-test reviewer'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run-live', action='store_true')
    parser.add_argument('--settings-database', type=Path)
    parser.add_argument('--settings-root', type=Path)
    parser.add_argument('--resume', type=Path, help='Resume a prior isolated rehearsal; completed stages and their evidence are retained.')
    parser.add_argument('--recheck-feedback',action='store_true',help='Reanalyse the saved fictional reaction and repeat its human/safety approval with current native execution tracing.')
    args = parser.parse_args()
    if not args.run_live:
        print('No live action. Add --run-live for paid native-model calls on isolated test cases; platform transport stays blocked.')
        return
    from belive import settings, public_learning, public_followups, reply_learning
    from belive.service import Service
    from belive.store import now
    from belive.workspace import selected_database
    from belive.hermes_native import runtime_info
    if args.settings_root:
        settings.ROOT = args.settings_root.resolve()
    active = args.settings_database or selected_database()
    configured = settings.load_settings(active)
    if configured.agent_engine != 'hermes' or not configured.llm_api_key:
        raise ValueError('Configure native Hermes and an authorised provider key first.')
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    directory = args.resume.resolve() if args.resume else ROOT / 'artifacts/public-learning-rehearsal' / stamp
    if args.resume and not directory.is_relative_to((ROOT / 'artifacts/public-learning-rehearsal').resolve()):
        raise ValueError('Resume only an isolated public-learning rehearsal directory.')
    directory.mkdir(parents=True,exist_ok=bool(args.resume))
    service = Service(directory / 'rehearsal.db')
    service.settings = configured
    service.ai.settings = configured
    original_generate=service.ai.generate
    def observed_generate(role,instruction,context,examples):
        value=original_generate(role,instruction,context,examples)
        if role=='Public Learning Review Agent':
            with (directory/'learning-review-observations.jsonl').open('a',encoding='utf-8') as trace:
                trace.write(json.dumps({'actual_reply':str(context.get('actual_reply','')),'review':value})+'\n')
        return value
    service.ai.generate=observed_generate
    report = {'started_at': now(), 'test_data': 'FICTIONAL_ISOLATED_WORKSPACE',
              'native_runtime': runtime_info(), 'provider': configured.llm_provider,
              'model': configured.llm_model, 'real_platform_requests': 0,
              'external_posts': 0, 'steps': {}, 'status': 'RUNNING'}
    if args.resume:
        report=json.loads((directory/'results.json').read_text(encoding='utf-8'))
        report.setdefault('previous_attempts',[]).append({key:report.get(key) for key in ('status','error','actual_model_calls','finished_at')})
        report.update(status='RUNNING',resumed_at=now())
        report.pop('error',None)

    def save():
        (directory / 'results.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')

    def command(name, **values):
        return service.command(name, {**values, '_actor': ACTOR}, secrets.token_hex(16))

    def case(identifier):
        with service.store.connect() as db:
            return service.store.get(db, 'case', identifier)

    def action(identifier, name, **values):
        return command('case_action', id=identifier, revision=case(identifier)['revision'], action=name, **values)

    def assess(title, question, source_id):
        with service.store.connect() as db:
            item=next((c for c in service.store.all(db,'case') if c.get('source_id')==source_id),None)
        if item is None:
            item = command('intake', title='[TEST] '+title, description=question,
                           platform='FACEBOOK', source_id=source_id)
        if not item.get('analysis'):
            service.analyse(item['id'])
        current = case(item['id'])
        if (current.get('analysis') or {}).get('report_type') != 'COMPLAINT':
            raise AssertionError('The real assessment did not classify this test as a complaint.')
        return current

    def draft(identifier):
        current = case(identifier)
        with service.store.connect() as db:
            if public_learning.current(service,db,current):
                return current['public_reply_preview']
        return service.prepare_public_preview(identifier, current['revision'], ACTOR)

    def step(name, data):
        report['steps'][name] = data
        save()
        print(json.dumps({'step': name, 'saved': True}), flush=True)

    transport = AssertionError('External platform transport is blocked in this native rehearsal')
    with patch('belive.connectors.request_json', side_effect=transport), \
         patch('belive.public_replies.request_json', side_effect=transport), \
         patch('belive.google_replies.request_json', side_effect=transport):
        try:
            if 'baseline' in report['steps']:
                source=case(report['steps']['baseline']['case_id'])
            else:
                source = assess('Public solved-case learning source', QUESTION, '910001_920001')
                baseline = draft(source['id'])
                if baseline['learning_provided']['experience_ids']:
                    raise AssertionError('The isolated baseline unexpectedly received a lesson.')
                step('baseline', {'case_id': source['id'], 'question': QUESTION, 'draft': baseline,
                                  'assessment': case(source['id'])['analysis']})

            if 'approved_solved_case_lesson' in report['steps']:
                lesson={'id':report['steps']['approved_solved_case_lesson']['lesson_id']}
            else:
                action(source['id'], 'acknowledge', owner=ACTOR)
                action(source['id'], 'verify_staff_close', confirmed=True,
                       note='FICTIONAL TEST OUTCOME: staff checked the example documentation and completed this scripted case. No real repair or tenant outcome is claimed.')
                lesson = command('feedback', id=source['id'], verdict='CORRECTED', publish_public=True,
                                 public_question=QUESTION, text=LESSON)
                step('approved_solved_case_lesson', {'source_case': source['id'], 'lesson_id': lesson['id'],
                                                     'reviewed_general_guidance': LESSON})

            after = assess('Same question after reviewed experience', QUESTION, '910001_920002')
            after_draft = report['steps'].get('same_question_after_approval',{}).get('draft') or draft(after['id'])
            if lesson['id'] not in after_draft['learning_used']['experience_ids']:
                raise AssertionError('The later public draft did not confirm use of the approved solved-case lesson.')
            step('same_question_after_approval', {'case_id': after['id'], 'question': QUESTION, 'draft': after_draft})

            later_question = ('The shared corridor is noisy late at night again. I do not want to argue '
                              'with neighbours. What observations should I record for my complaint?')
            later = assess('Later matching public complaint', later_question, '910001_920003')
            later_draft = report['steps'].get('later_matching_reuse',{}).get('draft') or draft(later['id'])
            if lesson['id'] not in later_draft['learning_used']['experience_ids']:
                raise AssertionError('The later matching complaint did not confirm reuse of the saved lesson.')
            step('later_matching_reuse', {'case_id': later['id'], 'question': later_question, 'draft': later_draft})

            # This controlled historical reply is intentionally generic. It is a
            # fixture of a prior interaction, never a fabricated live publication.
            fixture = assess('Historical public reaction fixture', QUESTION, '910001_920004')
            with service.store.connect() as db:
                reactions = [x for x in service.store.all(db,'reply_learning') if x['case_id']==fixture['id']]
            if not reactions:
                selected = command('source', platform='FACEBOOK', resource='910001/feed', authorised=True)
                original = {'id': fixture['source_id'], 'text': QUESTION, 'provider_verified': True,
                            'source_author_key': 'FACEBOOK:930001', 'platform_root_id': '910001_940001'}
                posted_at = datetime.now(timezone.utc)-timedelta(minutes=2)
                receipt = '910001_950001'
                with service.store.connect() as db:
                    _seed_reaction_fixture(service,db,fixture,selected,original,posted_at,receipt,public_followups)
                    reply_learning.discover(service, db, fixture['id'])
                    reactions = [x for x in service.store.all(db, 'reply_learning') if x['case_id'] == fixture['id']]
            if len(reactions) != 1:
                raise AssertionError('The confirmed historical-reply fixture did not capture exactly one reaction.')
            reaction_id = reactions[0]['id']
            if args.recheck_feedback:
                current_reaction=reactions[0]
                if current_reaction.get('approved'):
                    command('reply_learning_action',id=reaction_id,revision=current_reaction['revision'],action='revoke')
                    with service.store.connect() as db:current_reaction=service.store.get(db,'reply_learning',reaction_id)
                command('reply_learning_action',id=reaction_id,revision=current_reaction['revision'],action='analyse')
            reply_learning.execute(service, reaction_id)
            with service.store.connect() as db:
                reaction = service.store.get(db, 'reply_learning', reaction_id)
            if 'native_public_reaction_analysis' not in report['steps']:
                step('native_public_reaction_analysis', {'record': reaction, 'transport': 'SIMULATED_HISTORICAL_FIXTURE'})
            elif args.recheck_feedback:
                step('reaction_reanalysis_with_native_trace',{'record':reaction,'transport':'SIMULATED_HISTORICAL_FIXTURE'})
            if reaction['status'] in {'PROPOSED','APPROVED'}:
                if reaction['status']=='PROPOSED':
                    command('reply_learning_action', id=reaction_id, revision=reaction['revision'],
                            action='approve', confirmed=True, tip=reaction['tip'])
                    reply_learning.execute(service, reaction_id)
                with service.store.connect() as db:
                    reviewed = service.store.get(db, 'reply_learning', reaction_id)
                if reviewed['status'] != 'APPROVED':
                    raise AssertionError('The reviewed public writing tip failed its native safety review.')
                tip_case = assess('Public reply after reviewed reaction', QUESTION, '910001_920005')
                tip_draft = draft(tip_case['id'])
                if reaction_id not in tip_draft['learning_used']['writing_tip_ids']:
                    raise AssertionError('The later public draft did not confirm use of the reviewed reaction tip.')
                step('approved_reaction_tip_reused', {'tip': reviewed, 'case_id': tip_case['id'], 'draft': tip_draft})
            else:
                step('reaction_observed_without_style_tip', {'cause': reaction.get('cause'), 'status': reaction['status'],
                                                            'reason': reaction.get('reason')})

            current_target=tip_case['id'] if reaction['status'] in {'PROPOSED','APPROVED'} else later['id']
            with service.store.connect() as db:
                before_revoke=public_learning.current(service,db,case(current_target))
            if not before_revoke:
                draft(current_target)
            command('feedback', id=source['id'], verdict='REJECTED')
            with service.store.connect() as db:
                stale = not public_learning.current(service, db, case(current_target))
            if not stale:
                raise AssertionError('Withdrawing the source lesson did not invalidate its earlier draft.')
            step('revocation', {'source_lesson': lesson['id'], 'earlier_public_draft_invalidated': stale})
            report['status'] = 'PASS'
        except Exception as exc:
            report.update(status='FAILED', error=str(exc) if isinstance(exc, AssertionError) else type(exc).__name__)
            from belive.ai import failure_code
            chain=[];cause=exc
            while cause is not None and len(chain)<4:
                chain.append({'type':type(cause).__name__,'code':failure_code(cause)})
                cause=cause.__cause__
            report['failure_chain']=chain
        finally:
            with service.store.connect() as db:
                executions = service.store.all(db, 'native_execution')
            report['native_executions'] = executions
            report['actual_model_calls'] = sum(x.get('api_calls', 0) for x in executions)
            report['finished_at'] = now()
            save()
    print(json.dumps({'status': report['status'], 'actual_model_calls': report['actual_model_calls'],
                      'roles': sorted({x.get('role', '') for x in executions}),
                      'external_posts': 0, 'results': str(directory / 'results.json')}), flush=True)
    if report['status'] != 'PASS':
        raise SystemExit(1)


def _seed_reaction_fixture(service,db,fixture,selected,original,posted_at,receipt,public_followups):
    current = service.store.get(db, 'case', fixture['id'])
    if not public_followups.enrich_original(service, db, selected, current, original):
        raise AssertionError('The labelled source fixture could not establish its binding.')
    binding = service.store.get(db, 'case', fixture['id'])['public_collection_binding']
    service.store.put(db, 'public_reply_attempt', {
        'id': 'PUBSEND-FICTIONAL-REACTION', 'case_id': fixture['id'], 'result': {
            'attempt_id': 'PUBSEND-FICTIONAL-REACTION', 'status': 'POSTED', 'platform': 'FACEBOOK',
            'receipt_id': receipt, 'target_id': fixture['source_id'],
            'text': 'Thank you for your feedback. Please contact support privately.',
            'at': posted_at.isoformat(), 'posted_at': posted_at.isoformat(),
            'public_collection_binding': binding, 'test_transport': 'SIMULATED_HISTORICAL_FIXTURE'}})
    row = {'case_id': fixture['id'], 'platform': 'FACEBOOK', 'id': '910001_960001',
           'text': 'That generic reply did not answer my question about documenting late-night corridor noise. Please explain what observations I should record instead of sending me elsewhere.',
           'provider_verified': True, 'source_author_key': 'FACEBOOK:930001',
           'parent_source_id': receipt, 'conversation_root_id': fixture['source_id'],
           'platform_root_id': '910001_940001',
           'source_created_at': (posted_at+timedelta(minutes=1)).isoformat()}
    public_followups.record(service, db, selected, row)

if __name__ == '__main__':
    main()
