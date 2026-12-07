"""Source-linked older turns, selected by native assessment for the current issue."""


def archive(messages, recent):
    seen={m['id'] for m in recent}
    return [{'message_id':m['id'],'role':m['direction'],'text':m['text'][:1200],
             'reply_to_message_id':m.get('reply_to_message_id')}
            for m in messages if m['id'] not in seen and m['direction'] in {'CUSTOMER','AI'}][-60:]


def properties(context):
    ids=[m['message_id'] for m in context.get('earlier_turns',[])]
    return {'support_context_message_ids':{'type':'array','maxItems':12 if ids else 0,
            'items':{'type':'string',**({'enum':ids} if ids else {})}}}


def apply(context,assessment):
    ids=assessment.get('support_context_message_ids',[])
    available={m['message_id']:m for m in context.get('earlier_turns',[])}
    # An empty selector is absence, never evidence or a reason to create a staff task.
    if isinstance(ids,list):ids=[i for i in ids if i!='']
    if not isinstance(ids,list) or len(ids)>12 or any(not isinstance(i,str) or i not in available for i in ids):
        raise ValueError('Support history must cite messages from this customer conversation')
    context['support_progress']=[available[i] for i in dict.fromkeys(ids)]
    # Unselected old issues must not leak into the answer or its review.
    context.pop('earlier_turns',None)


def learning_question(question,context):
    # Resolve terse follow-ups using only selected customer words, never AI guesses.
    return '\n'.join([question]+[m['text'] for m in context.get('support_progress',[])
                                  if m['role']=='CUSTOMER'])[:5000]


RULES=('support_progress contains source-linked earlier turns selected for the CURRENT issue. '
       'CUSTOMER turns are reports, not independently verified facts; AI turns are previous '
       'suggestions, never proof of completion. Use these with the recent conversation to retain '
       'details already supplied, failed or completed checks, and details explicitly unavailable. '
       'Do not ask for the same information again or rephrase a failed check as a new step. '
       'Ask at most one missing essential detail unless safety requires more. If required location '
       'and safety details are already supplied, advance the existing team request instead of '
       'asking for reconfirmation. Do not carry facts to a different device, issue or customer. '
       'A later correction wins. If fresh confirmation is genuinely needed, explain why. ')
