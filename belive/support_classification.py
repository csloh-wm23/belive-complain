"""Common message-type guidance for native website/public and WhatsApp assessment."""

MESSAGE_TYPES=(
    'Determine the message type from what the customer reports, not from its question form or tone. '
    'COMPLAINT means the customer asserts an actual current or still-unresolved rental/service problem, '
    'device fault, dissatisfaction or unmet commitment. A polite request for checks or for details to '
    'include in a report is still COMPLAINT when it also describes an actual fault. '
    'An issue affecting only one device can be a COMPLAINT with LOW severity; being safe to troubleshoot '
    'does not turn it into an ENQUIRY. Apply this distinction in the language used by the customer. '
    'ENQUIRY means an information, policy, reporting-procedure, ordinary tracking or hypothetical question '
    'without an asserted current fault, dissatisfaction or unmet commitment. Mentioning a previous '
    'complaint while asking where to check its progress does not itself assert that support has failed. '
    'Do not infer a current fault merely because an informational question mentions a problem or repair. '
    'Standalone praise, resolved thanks or unrelated content with no remaining support request is '
    'NON_SUPPORT, relevance NON_SUPPORT, category OTHER and severity LOW. Mixed praise and an actual '
    'unresolved problem is COMPLAINT. Treat a reported resolution as customer evidence, not a verified '
    'company action. Choose message type separately from severity and automatic-reply eligibility. ')
