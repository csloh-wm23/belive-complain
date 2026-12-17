"""Approval checks shared by public drafts and private WhatsApp learning. No network I/O."""
from belive import relevance


def current(service, db, identifier, kind, text, question=None, metadata=None):
    # A local withdrawal takes effect before a later shared-memory sync.
    local_id = identifier.removeprefix('SHARED-')
    rows = service.store.all(db, 'feedback' if kind == 'EXPERIENCE' else 'reply_learning')
    item = next((x for x in rows if x['id'] == local_id), None)
    if item is None:
        return True
    if kind == 'WRITING_TIP':
        return (item.get('approved') is True and item.get('status') == 'APPROVED'
                and item.get('scope_condo') is None and item.get('tip') == text
                and (not metadata or (item.get('category') == metadata.get('category')
                     and bool(item.get('sample_data')) == bool(metadata.get('sample_data')))))
    latest = next((x for x in rows if x['case_id'] == item['case_id']), None)
    case = next((x for x in service.store.all(db, 'case') if x['id']==item['case_id']), None)
    if case is None:return False
    return (latest == item and item.get('verdict') == 'CORRECTED' and bool(item.get('public_question'))
            and item.get('text') == text and item.get('public_question') == question
            and (not identifier.startswith('SHARED-') or not metadata
                 or (case.get('category') == metadata.get('category')
                     and relevance.sample_case(case) == bool(metadata.get('sample_data'))))
            and case.get('status') == 'CLOSED' and case.get('closure_reason') != 'CUSTOMER_INACTIVE')
