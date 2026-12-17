"""Actual native Hermes, copied approved knowledge, isolated simulated transport.

Exercises normal feedback rejection/restoration without changing live knowledge.
No expected reply, source ID or route is included in the customer prompt.
"""
import json
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
from belive.service import Service
from belive.settings import load_settings
from belive.workspace import selected_database
from belive.store import now
from belive import whatsapp as wa
from rehearse_autonomous_support import seed_approved


def main():
    source = selected_database()
    settings = load_settings(source)
    assert settings.agent_engine == 'hermes' and settings.llm_provider == 'openai'
    folder = ROOT / 'data/restoration-native' / secrets.token_hex(4)
    folder.mkdir(parents=True)
    service = Service(folder / 'qa.db')
    service.settings = settings
    service.ai.settings = settings
    result = {'type': 'REAL_NATIVE_HERMES_SIMULATED_WHATSAPP', 'at': now(),
              'approved_snapshot': seed_approved(service, source), 'rounds': []}
    question = 'Our shared laundry room Wi-Fi keeps dropping in the evening. What details should I record, and can you give me a simple example of how to report it?'
    with service.store.connect() as db:
        _, lessons = wa._approved_learning(service, db, question, simulated=True)
        lesson = next(x for x in lessons if 'shared room' in x['question'])
        source_feedback = service.store.get(db, 'feedback', lesson['id'])
    result['original_lesson_id'] = lesson['id']

    def save():
        (folder / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')

    def run(name, text):
        intake = service.command('wa_simulate', {'customer': 'restore-qa-' + name, 'text': text}, secrets.token_hex(16))
        wa.process_thread(service, intake['thread_id'])
        with service.store.connect() as db:
            out = next(x for x in service.store.all(db, 'wa_outgoing') if x['thread_id'] == intake['thread_id'])
            executions = {x['id']: x for x in service.store.all(db, 'native_execution')}
            requests = [x for x in service.store.all(db, 'wa_staff') if x['thread_id'] == intake['thread_id']]
        row = {'round': name, 'customer': text,
               **{k: out.get(k) for k in ('id', 'text', 'status', 'handling', 'sources', 'experience_ids', 'learning_provided', 'native_reply_verified', 'decision_reason', 'decision_trace')},
               'classification': {k: out.get('assessment', {}).get(k) for k in ('report_type', 'category', 'severity')},
               'executions': [{k: executions[i].get(k) for k in ('role', 'engine', 'agent_class', 'api_calls', 'executed_tools')} for i in out.get('native_execution_ids', [])],
               'staff_requests': len(requests)}
        result['rounds'].append(row)
        save()
        print(json.dumps(row, ensure_ascii=True), flush=True)
        assert out['status'] == 'SIMULATED' and out['native_reply_verified']
        assert any(e['role'] == 'WhatsApp Reply Safety Agent' and e['agent_class'] == 'run_agent.AIAgent' and e['api_calls'] > 0 for e in row['executions'])
        return row

    run('approved', question)
    service.command('feedback', {'id': source_feedback['case_id'], 'verdict': 'REJECTED'}, secrets.token_hex(16))
    revoked = run('revoked', question)
    assert lesson['id'] not in revoked['learning_provided']['experience_ids']
    assert lesson['id'] not in revoked['sources']
    restored = service.command('feedback', {'id': source_feedback['case_id'], 'verdict': 'CORRECTED',
        'text': lesson['answer'], 'public_question': lesson['question'], 'publish_public': True}, secrets.token_hex(16))
    result['restored_lesson_id'] = restored['id']
    after = run('restored', question)
    result['restored_actual_reuse'] = restored['id'] in after['experience_ids']
    # A separate source-ablation control: the original fourth question with no lesson.
    service.command('feedback', {'id': source_feedback['case_id'], 'verdict': 'REJECTED'}, secrets.token_hex(16))
    run('sop_only_fourth_question', '假设公共自习区的 Wi-Fi 傍晚经常中断，报告里应该写哪些资料？')
    with service.store.connect() as db:
        requests = service.store.all(db, 'wa_staff')
    for req in requests:
        service.command('wa_staff_complete', {'thread_id': req['thread_id'], 'request_id': req['id'],
            'request_revision': req['revision'], 'confirmed': True, 'outcome': 'TEST_COMPLETED',
            'note': 'Isolated fictional rehearsal completed; no real maintenance or verified repair.'}, secrets.token_hex(16))
    result['completed_at'] = now()
    save()
    print('COMPLETE ' + str(folder / 'results.json'), flush=True)
    assert result['restored_actual_reuse'], 'Restored experience was available but not cited; inspect the observed evidence.'


if __name__ == '__main__':
    main()
