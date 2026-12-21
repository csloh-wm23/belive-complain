const $=id=>document.getElementById(id),esc=s=>String(s??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
let token=document.querySelector('meta[name="csrf-token"]').content;
const labels={ANSWERED:'Answer accepted',AI_PENDING:'AI assistance',AWAITING_CONTACT:'Awaiting private contact',HUMAN_REVIEW:'Needs staff',IN_PROGRESS:'Staff handling',FOLLOW_UP:'Follow-up',VERIFIED:'Verified',CLOSED:'Closed',SKIPPED:'Not a support request'};
let data={cases:[],tenants:[],condos:[],examples:[],outbox:[],sources:[],audit:[],reports:{},tasks:[]}, selected=null,busy=false,authState=null,linkedCaseHandled=false;
const publicSendKeys=new Map();
const setText=(id,text)=>{const element=$(id);if(element)element.textContent=text;};
function notice(text,error=false){$('notice').hidden=false;$('notice').textContent=text;$('notice').className=error?'error':'';}
const connectionLostMessage='Connection lost. Keep the BeLive launcher running.';
async function request(route,p,requestKey){
    const hasBody=p!==undefined;
    const options={method:hasBody?'POST':'GET',headers:{'Content-Type':'application/json','X-CSRF-Token':token},body:hasBody?JSON.stringify(p):undefined};
    if(hasBody)options.headers['Idempotency-Key']=requestKey||crypto.randomUUID();
    let response=await fetch('/api/'+route,options);
    let value=await response.json();
    if(response.status===403&&value.code==='STALE_CSRF'){
        const auth=await request('auth');
        if(auth.csrf_token){
            options.headers['X-CSRF-Token']=auth.csrf_token;
            response=await fetch('/api/'+route,options);
            value=await response.json();
        }
    }
    if(!response.ok)throw Error(value.error||'Request failed');
    if(route==='auth'&&value.csrf_token)token=value.csrf_token;
    return value;
}
async function run(route,p,requestKey){if(busy)throw Error('Wait for the current operation.');busy=true;const locked=[...document.querySelectorAll('button,input,textarea,select')].filter(e=>!e.disabled);locked.forEach(e=>e.disabled=true);try{const value=await request(route,p,requestKey);await refresh();notice('Saved.');return value;}finally{locked.forEach(e=>e.disabled=false);busy=false;}}
function navigate(view){if(!document.querySelector(`[data-page="${CSS.escape(view)}"]`))view='overview';if(location.hash!=='#'+view)history.pushState(null,'','#'+view);document.querySelectorAll('[data-page]').forEach(e=>e.hidden=e.dataset.page!==view);document.querySelectorAll('[data-view]').forEach(e=>{e.classList.toggle('active',e.dataset.view===view);e.setAttribute('aria-current',e.dataset.view===view?'page':'false');});const names={'maintenance-queue':'Maintenance queue','customer-records':'Customer records','staff-help':'Staff help',whatsapp:'Customer Support','whatsapp-settings':'WhatsApp settings',overview:'Command center',cases:'Support cases',notifications:'Messages',sources:'Public reviews',memory:'Self-learning',settings:'AI & knowledge',database:'Data & backups',activity:'Reports & activity'};const nav=document.querySelector(`[data-view="${view}"]`);if(nav?.closest('details'))nav.closest('details').open=true;$('pageTitle').textContent=names[view];$('crumb').textContent=names[view];window.scrollTo(0,0);}
const level=c=>c.complaint_level||({LOW:'SIMPLE',MEDIUM:'MODERATE',HIGH:'HIGH',CRITICAL:'HIGH'}[c.severity]||'CHECKING');
const side=c=>['GOOGLE','FACEBOOK','THREADS','MANUAL_PUBLIC'].includes(c.platform)?'Proactive discovery':'Reactive support';
const pill=value=>`<span class="pill ${String(value).toLowerCase()}">${esc(labels[value]||value)}</span>`;
function rows(cases){return cases.map(c=>`<tr><td><button class="case-link" data-case="${c.id}">${esc(c.title)}</button><small>${esc(side(c))} · ${esc(c.id)} · ${esc(c.tenant_id||'Unverified tenant')} · ${esc(c.category)}${c.entrypoint==='TENANT_WEBSITE'?' · BeLive website':''}</small></td><td>${pill(level(c))}</td><td>${pill(c.status)}${staffAlert(c)?`<small>${esc(alertReason(c))}</small>`:''}</td><td>${esc(c.owner||(c.automatic_answer&&!c.handoff?'AI routine support':'Unassigned'))}</td><td>${esc(c.next_action||labels[c.status])}<small class="${c.overdue?'error':''}">${c.due_at?esc(new Date(c.due_at).toLocaleString())+(c.overdue?' · OVERDUE':''):'No deadline recorded'}</small></td></tr>`).join('')||'<tr><td colspan="5" class="empty">No complaints yet. Add one manually, wait for a tenant request, or configure an authorised public source.</td></tr>';}
const complaintQueues={
    staff:c=>c.status==='HUMAN_REVIEW',
    working:c=>c.status==='IN_PROGRESS',
    followup:c=>['FOLLOW_UP','VERIFIED'].includes(c.status),
    closed:c=>['CLOSED','SKIPPED','ANSWERED'].includes(c.status),
    all:()=>true
};
let complaintQueue='all';
const assignedToMe = c => Boolean(c.owner) && (c.owner_id ? c.owner_id===data.operator.id : c.owner===data.operator.name);
const staffAlert = c => !complaintQueues.closed(c) && (c.overdue || ['HIGH','CRITICAL'].includes(c.severity) || (c.status==='HUMAN_REVIEW'&&!c.owner));
const alertReason = c => [c.severity==='CRITICAL'?'Immediate safety risk':c.severity==='HIGH'?'High urgency':'',c.overdue?'Overdue':'',!c.owner?'Unassigned':''].filter(Boolean).join(' · ');
$('staffAlerts').onclick=()=>{
    complaintQueue='all';
    $('search').value='';$('statusFilter').value='';$('queueFilter').value='ALERTS';$('queueFilter').closest('details').open=true;
    navigate('cases');renderCases();
};
function renderCases(){
    const query=$('search').value.trim().toLowerCase(),status=$('statusFilter').value,focus=$('queueFilter').value;
    const matches=data.cases.filter(c=>complaintQueues[complaintQueue](c)&&(!status||c.status===status)
        &&(!focus||(focus==='MINE'?assignedToMe(c):focus==='ALERTS'?staffAlert(c):focus==='OVERDUE'?c.overdue:focus==='UNASSIGNED'?!c.owner&&!complaintQueues.closed(c):['HIGH','CRITICAL'].includes(c.severity)))
        &&[c.title,c.description,c.tenant_id,c.id,c.reported_location?.property,c.reported_location?.unit,c.reported_location?.address].join(' ').toLowerCase().includes(query));
    const priority=c=>c.severity==='CRITICAL'?0:c.severity==='HIGH'?1:c.overdue?2:3;
    matches.sort((a,b)=>priority(a)-priority(b) || (data.operator.role==='SUPPORT' ? Number(assignedToMe(b))-Number(assignedToMe(a)) : 0));
    $('caseRows').innerHTML=matches.length?rows(matches):'<tr><td colspan="5" class="empty">No matching complaints. Choose All or clear your filters.</td></tr>';
    document.querySelectorAll('[data-complaint-queue]').forEach(button=>{
        const queue=button.dataset.complaintQueue;
        button.setAttribute('aria-pressed',String(queue===complaintQueue));
        button.querySelector('span').textContent=data.cases.filter(complaintQueues[queue]).length;
    });
}
function publicSourceName(c){
    if(c.public_test_fixture)return (({FACEBOOK:'Facebook',THREADS:'Threads',GOOGLE:'Google Reviews'})[c.platform]||c.platform)+' · registered fictional test';
    if(c.platform==='THREADS'&&c.public_source_kind==='THREADS_OWN_REPLY_TEST')return 'Threads · own-account test';
    if(c.platform==='THREADS'&&c.public_source_kind==='THREADS_OWN_REPLY')return /^\s*TEST(?:\s|—|:|-)/i.test(c.description)?'Threads account reply · earlier test':'Threads account reply · earlier capture';
    if(c.platform!=='FACEBOOK')return ({GOOGLE:'Google Reviews',THREADS:'Threads'})[c.platform]||c.platform;
    if(c.public_source_kind==='FACEBOOK_COMMENT')return 'Facebook comment';
    if(c.public_source_kind==='FACEBOOK_PAGE_POST')return /^\s*TEST(?:\s|—|:|-)/i.test(c.description)?'Facebook Page post · earlier test':'Facebook Page post · earlier capture';
    return 'Facebook · source type not recorded';
}
function publicSourceNotice(c){
    if(c.public_test_fixture)return '<p class="verification">Registered fictional collection test. This exact public item uses the normal collection and AI workflow to demonstrate sample learning. It is not a real tenant complaint. Its reply stays draft-only and this case cannot become an approved customer lesson.</p>';
    if(c.platform==='THREADS'&&c.public_source_kind==='THREADS_OWN_REPLY_TEST')return '<p class="verification">Test only: this labelled reply came from your connected account and was allowed by a temporary, exact-reply exception. It used the normal collection and AI workflow. It is not a real customer complaint, and its AI reply cannot be posted.</p>';
    if(c.platform==='THREADS'&&c.public_source_kind==='THREADS_OWN_REPLY')return '<p class="muted">Earlier reply from the connected Threads account. Current monitoring excludes the account’s own replies. This saved case remains as earlier evidence, even when a fresh scan finds no new customer items.</p>';
    if(c.platform!=='FACEBOOK')return '';
    const note=c.public_source_kind==='FACEBOOK_PAGE_POST'
        ?'This earlier capture contains the Page post itself. Current Facebook monitoring collects public comments under Page posts.'
        :c.public_source_kind==='FACEBOOK_COMMENT'
            ?'Collected from a public Facebook comment.'+(!c.tenant_id?' The author’s tenancy has not been verified.':'')
            :'The saved source type is not recorded. Check the source before presenting this as a customer comment.';
    return `<p class="muted">${esc(note)}</p>`;
}
function publicSourceLink(c){
    if(c.platform==='FACEBOOK'&&c.public_source_kind==='FACEBOOK_COMMENT'){
        const links=[];
        if(c.public_url&&c.public_url!==c.parent_public_url)links.push(`<a href="${esc(c.public_url)}" target="_blank" rel="noopener noreferrer">Open original Facebook comment ↗</a>`);
        if(c.parent_public_url)links.push(`<a href="${esc(c.parent_public_url)}" target="_blank" rel="noopener noreferrer">Open parent post ↗</a>`);
        const missing=!c.public_url||c.public_url===c.parent_public_url;
        const note=c.parent_public_url?'Exact comment link unavailable. The parent-post link provides context only.':'Exact comment link unavailable.';
        return (links.length?'<p>'+links.join(' · ')+'</p>':'')+(missing?`<p class="muted">${note}</p>`:'');
    }
    const href=c.review_url||c.public_url;
    if(!href)return '';
    let label='Open original source';
    if(c.platform==='FACEBOOK')label=c.public_source_kind==='FACEBOOK_PAGE_POST'?'Open Facebook Page post':'Open Facebook source';
    else if(c.platform==='GOOGLE'){
        if(c.review_url||/^https:\/\/(?:www\.)?google\.com\/maps\/(?:reviews\/|contrib\/\d+\/place\/[^/?#]+)/i.test(href))label='Open original Google review';
        else if(/^https:\/\/(?:www\.)?google\.com\/maps\/place\//i.test(href))label='Open Google Maps listing';
        else label='Open Google Maps source';
    }
    return `<p><a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${label} ↗</a></p>`;
}
function sourceName(source){
    if(source.platform==='FACEBOOK')return source.resource.endsWith('/feed')?'Facebook · Page customer comments · '+source.resource:'Facebook · Selected post comments · '+source.resource;
    if(source.platform==='THREADS'&&source.resource.endsWith('/threads')){
        const account=source.account_name?' @'+String(source.account_name).replace(/^@/,''):'';
        return 'Threads'+account+' · New posts & replies';
    }
    return source.platform+' · '+source.resource;
}
const sourceEditWarning='An edited comment could not be matched safely. Check Source evidence and activity in the affected case.';
function sourceScanSummary(source){
    if(!source.last_scan)return 'Waiting for the first check';
    const checkedAt=new Date(source.last_scan).toLocaleString();
    if(typeof source.last_new_count==='number'){
        const counts=[`${source.last_new_count} new cases`, `${source.last_updated_count??0} updated cases`];
        if(typeof source.last_seen_count==='number')counts.push(`${source.last_seen_count} items seen`);
        if(source.last_deferred_count>0)counts.push(`${source.last_deferred_count} queued for next check`);
        if(source.last_followup_count>0)counts.push(`${source.last_followup_count} customer replies added to existing cases`);
        if(['FAILED','PARTIAL'].includes(source.followup_status))counts.push('Some customer follow-ups need another check; initial collection retained');
        return counts.join(' · ')+' · '+checkedAt;
    }
    return `${source.last_count??0} items checked · ${checkedAt}`;
}
function sourceScope(source){
    const days=esc(source.lookback_days||30);
    const testNotice=source.platform!=='THREADS'||!source.own_reply_test_id?'':source.own_reply_test_used_at
        ?'<p class="verification">Own-account test exception used. Other company replies remain excluded. Open the test case to inspect its assessment and draft.</p>'
        :Date.parse(source.own_reply_test_expires_at)>Date.now()
            ?`<p class="verification">Own-account test enabled for one labelled reply until ${esc(new Date(source.own_reply_test_expires_at).toLocaleString())}. Other company replies stay excluded. Test drafts cannot be posted.</p>`:'';
    if(source.platform==='GOOGLE')return `<p class="muted">Reads up to 25 reviews updated within the last ${days} days from the authorised Google Business Profile API. This setting does not change individual review-link imports or the separate browser collection tool. It does not provide complete review history.</p>`;
    if(source.platform==='THREADS')return testNotice+(source.resource.endsWith('/threads')
        ?`<p class="muted">Checks up to 25 connected-account posts and 25 top-level replies per post within the last ${days} days. Imports up to 25 new or changed replies per run; remaining discovered replies wait for another check. Your account’s own replies are excluded. This does not search all Threads posts or provide complete history.</p>`
        :`<p class="muted">Reads up to 25 top-level replies from the last ${days} days on this selected post. The parent post can be older. Your account’s own replies are excluded. This does not provide complete reply history.</p>`);
    if(source.platform!=='FACEBOOK')return '';
    return source.resource.endsWith('/feed')
        ?`<p class="muted">Checks up to 25 Page-owned posts and 25 top-level comments per post within the last ${days} days. Imports up to 25 new or changed comments per run; remaining discovered comments wait for another check. Your Page’s own posts and replies are excluded. This does not read complete comment history or verify the authors as tenants.</p>`
        :`<p class="muted">Reads up to 25 top-level comments from the last ${days} days on this selected post. The parent post can be older. Your Page’s own replies are excluded. This does not read complete comment history or verify the authors as tenants.</p>`;
}
function simpleSourceSetting(s){
    if(!s.enabled||!s.authorised)return '';
    const on=s.auto_reply_simple===true&&Boolean(s.auto_reply_since);
    const summary=on?'Automatic SIMPLE replies on since '+esc(new Date(s.auto_reply_since).toLocaleString()):'Staff review before posting';
    if(data.operator.role!=='ADMIN')return `<p class="muted">${summary}</p>`;
    return `<div class="record-card">
        <strong>${summary}</strong>
        <p>BeLive can post matching, pre-approved help text for SIMPLE complaints created after activation and less than 24 hours old. Staff review older items, edits, follow-ups and AI-written drafts.</p>
        <label><input type="checkbox" data-auto-simple="${esc(s.id)}" ${on?'checked':''}> Send approved SIMPLE replies automatically on this source</label>
        ${on?'<small>Uncheck to stop automatic replies.</small>':`<div data-auto-consent hidden>
            <p>BeLive will post publicly as the connected account without asking you to approve each reply. Confirm only if you can authorise posting on ${esc(sourceName(s))}.</p>
            <button type="button" class="primary" data-enable-simple="${esc(s.id)}">Confirm automatic posting</button>
        </div>`}
    </div>`;
}
function sourceTarget(s){
    return {id:s.id,platform:s.platform,resource:s.resource,authorised:s.authorised};
}
$('sourcesList').addEventListener('change',async event=>{
    const input=event.target;
    if(!input.dataset.autoSimple)return;
    const source=data.sources.find(s=>s.id===input.dataset.autoSimple);
    if(!source)return;
    const consent=input.closest('.record-card').querySelector('[data-auto-consent]');
    if(consent){consent.hidden=!input.checked;return;}
    if(!input.checked){
        try{await run('source',{...sourceTarget(source),auto_reply_simple:false});}
        catch(error){input.checked=true;notice(error.message,true);}
    }
});
function renderDiscoveries(){
    const platformNames={GOOGLE:'Google Reviews',FACEBOOK:'Facebook',THREADS:'Threads'};
    const matches=data.cases.filter(c=>Object.hasOwn(platformNames,c.platform)&&c.status!=='SKIPPED');
    const filter=$('discoveryPlatform');
    const showFilter=new Set(matches.map(c=>c.platform)).size>1;
    filter.closest('label').hidden=!showFilter;
    if(!showFilter)filter.value='';
    const selectedPlatform=filter.value;
    const signature=c=>c.description.trim().replace(/\s+/g,' ').toLowerCase();
    const platformsByText=new Map();
    for(const c of matches){
        const key=signature(c);
        if(!platformsByText.has(key))platformsByText.set(key,new Set());
        platformsByText.get(key).add(c.platform);
    }
    $('discoveryFindings').innerHTML=matches.filter(c=>!selectedPlatform||c.platform===selectedPlatform).map(c=>{
        const duplicates=platformsByText.get(signature(c));
        return `<article class="record-card"><div class="card-heading"><strong>${esc(publicSourceName(c))}</strong>${pill(c.status)}</div>
            <button class="case-link" data-case="${esc(c.id)}">${esc(c.title)} · ${esc(c.id)}</button>
            <p>${esc(c.description)}</p><small>Source: ${esc(c.source_id)} · Found ${esc(new Date(c.created_at).toLocaleString())}</small>
            ${c.public_reply?.automatic?`<small>Automatic SIMPLE reply · ${esc(c.public_reply.status)}</small>`:''}
            ${publicSourceNotice(c)}
            ${publicSourceLink(c)}
            ${duplicates.size>1?'<p>Possible cross-platform duplicate: identical text was found on another platform.</p>':''}</article>`;
    }).join('')||'<p>No matching discoveries yet.</p>';
    const sources=data.sources.filter(s=>s.enabled);
    const tasks=new Set(data.tasks||[]);
    const running=sources.some(source=>tasks.has('source-'+source.id));
    $('scanAllSources').disabled=running||!sources.length;
    $('scanAllSources').textContent=running?'Collecting…':'Collect feedback now';
    $('scanSummary').textContent=sources.length
        ? `${sources.length} enabled source(s). Scheduled checks every ${data.source_interval_minutes} min while BeLive is running.`
        : 'An administrator needs to connect an authorised Google Reviews, Facebook or Threads source first.';
    const scanErrors={CONNECTOR_NOT_CONFIGURED:'API token missing',FACEBOOK_VERSION_REQUIRED:'Facebook API version missing',
        CONNECTOR_READ_FAILED:'Platform read failed. Check API access, token and source ID.'};
    $('scanResults').hidden=!sources.length;
    $('scanResults').innerHTML=sources.map(source=>{
        const result=tasks.has('source-'+source.id)?'Reading recent items…'
            :source.error==='PUBLIC_SOURCE_EDIT_REVIEW_REQUIRED'?sourceScanSummary(source)+' - '+sourceEditWarning
            :source.error?scanErrors[source.error]||'Platform read failed'
            :sourceScanSummary(source);
        const name=source.platform==='FACEBOOK'||(source.platform==='THREADS'&&source.resource.endsWith('/threads'))?sourceName(source):platformNames[source.platform];
        return `<li><strong>${esc(name)}</strong> · ${esc(result)}${source.auto_reply_simple?' · Automatic SIMPLE replies on':''}</li>`;
    }).join('');
    if(document.activeElement!==$('scanInterval'))$('scanInterval').value=data.source_interval_minutes;
}
document.querySelector('[data-page="cases"]').addEventListener('click',event=>{
    const button=event.target.closest('[data-complaint-queue]');
    if(!button)return;
    complaintQueue=button.dataset.complaintQueue;
    $('statusFilter').value='';
    $('queueFilter').value='';
    renderCases();
});
function menus(){for(const [selector,items,label] of [['.tenant-select',data.tenants,t=>t.id+' · '+t.unit_ref],['.condo-select',data.condos,c=>c.name+' · '+c.id]])document.querySelectorAll(selector).forEach(select=>{const before=select.value;select.innerHTML='<option value="">Choose a record…</option>'+items.map(x=>`<option value="${esc(x.id)}">${esc(label(x))}</option>`).join('');select.value=before;});}
function render(){window.dispatchEvent(new CustomEvent('belive:status',{detail:data}));$('operatorName').textContent=data.operator.name+' · '+data.operator.role;document.querySelectorAll('[data-admin]').forEach(e=>e.hidden=data.operator.role!=='ADMIN');menus();renderCases();$('recentCases').innerHTML=rows(data.cases.slice(0,5));const needs=data.cases.filter(staffAlert);$('staffAlertCount').textContent=needs.length;$('navCount').textContent=data.cases.filter(c=>!['CLOSED','SKIPPED','ANSWERED'].includes(c.status)).length;
$('aiStatus').textContent=data.readiness?.ai?(data.readiness.engine==='hermes'?'Native Hermes · '+data.readiness.model:'Direct model API · not native Hermes'):'AI setup required · staff fallback';
$('metrics').innerHTML=[['Open complaints',data.cases.filter(c=>!['CLOSED','SKIPPED','ANSWERED'].includes(c.status)).length,'cases'],['Need staff',data.cases.filter(c=>c.status==='HUMAN_REVIEW').length,'cases'],['Overdue follow-ups',data.reports.overdue||0,'cases'],['Messages to review',data.outbox.filter(m=>m.status==='PENDING_APPROVAL').length,'notifications']].map(([label,n,view])=>`<button class="metric" data-go="${view}"><span>${label}</span><strong>${n}</strong><small>Open workspace →</small></button>`).join('');
const proactivePlatforms=new Set(['GOOGLE','FACEBOOK','THREADS','MANUAL_PUBLIC']);
const proactiveCases=data.cases.filter(c=>proactivePlatforms.has(c.platform));
const reactiveCases=data.cases.filter(c=>!proactivePlatforms.has(c.platform));
const activeSources=data.sources.filter(s=>s.enabled).length;
setText('proactiveSummary',`${activeSources} monitored source${activeSources===1?'':'s'} · ${proactiveCases.length} discovered case${proactiveCases.length===1?'':'s'}`);
setText('reactiveSummary',`${reactiveCases.length} tenant or staff-submitted case${reactiveCases.length===1?'':'s'} · ${data.tenants.length} verified tenant${data.tenants.length===1?'':'s'}`);
setText('learningCount',String(data.examples.length));
setText('learningSummary',data.examples.length?`${data.public_lesson_count||0} available for public replies. Open Self-learning to see which cases matched them.`:'Close a verified case and review its outcome before the system learns from it.');
$('attention').innerHTML=needs.slice(0,3).map(c=>`<div class="attention-item"><small>${esc(c.id)} · ${esc(alertReason(c))}</small><h3>${esc(c.title)}</h3><p>${esc(c.review_reason)}</p><button data-case="${c.id}">Review case →</button></div>`).join('')||'<p class="empty">No cases currently awaiting staff.</p>';
$('outboxList').innerHTML=data.outbox.map(m=>`<article class="record-card"><div class="card-heading"><strong>${esc(m.kind)} · ${esc(m.target)}</strong>${pill(m.status)}</div><p class="source-text">${esc(m.text)}</p><small>${esc(m.entity)} · ${esc(m.id)}</small><p class="muted">${esc(m.outcome||'No delivery confirmed')}</p><div class="case-actions">${m.status==='PENDING_APPROVAL'?`<button data-approve="${m.id}">Approve this exact message</button><button data-reject="${m.id}">Reject</button>`:''}${m.status==='APPROVED'?`<button class="primary" data-deliver="${m.id}">Deliver approved message</button>`:''}</div></article>`).join('')||'<p class="empty">No queued notifications.</p>';
$('sourcesList').innerHTML=data.sources.map(s=>`<section class="card"><div class="card-heading"><h2>${esc(sourceName(s))}</h2>${pill(s.enabled?'MONITORING':'PAUSED')}</div><p>${esc(s.status)} · ${esc(s.error==='PUBLIC_SOURCE_EDIT_REVIEW_REQUIRED'?sourceEditWarning:s.error||'No reported error')} · ${esc(sourceScanSummary(s))}${s.enabled?` · Next check: ${esc(new Date(s.next_scan).toLocaleString())}`:''}</p>${sourceScope(s)}${simpleSourceSetting(s)}${s.enabled&&data.operator.role==='ADMIN'?`<button data-scan="${s.id}">Check recent feedback</button>`:''}<button data-admin data-toggle-source="${s.id}">${s.enabled?'Pause checks':'Resume checks'}</button></section>`).join('')||'<section class="card empty">No source configured. Nothing is collected automatically.</section>';
renderDiscoveries();
if(!sourceForm.contains(document.activeElement))updateSourceFields();
$('memoryExamples').innerHTML=data.examples.map(f=>`<section class="card example-card">
    <p class="eyebrow">${esc(f.provenance||'Staff-reviewed example')}${f.sample_data?' · Fictional data, not a real customer outcome':''}</p>
    <div class="card-heading"><strong>${f.public_active?'Approved public guidance':f.public_question?'Outside the current public lesson set':'Writing example'}</strong>${f.case_id?`<button class="text-button" data-case="${esc(f.case_id)}">Source case ${esc(f.case_id)} ↗</button>`:"<span>Shared team memory</span>"}</div>
    ${f.public_question?`<p><b>Matches:</b> ${esc(f.public_question)}</p>`:''}
    <blockquote>${esc(f.text)}</blockquote>
    ${f.translations?`<details><summary>Same approved experience · English / Bahasa Melayu / 中文</summary>${Object.entries(f.translations).map(([lang,v])=>`<p><strong>${esc(({en:'English',ms:'Bahasa Melayu',zh:'中文'})[lang]||lang)}</strong><br>${esc(v.question)}</p><p>${esc(v.answer)}</p>`).join('')}<p class="muted">Translations checked against the same approved original. Revoking this lesson stops all three versions.</p></details>`:f.public_active?`<p class="muted">Three-language versions: ${esc(f.translation_status==='NEEDS_REVIEW'?'translation needs review; original guidance retained':f.translation_status==='FAILED'?'temporarily unavailable; will retry': 'preparing in background; original guidance retained')}</p>`:''}
    ${f.public_active?`<p>Website matched cases: <strong>${f.matched_cases}</strong></p>`:''}
    <p>Current public drafts: matched ${Number(f.public_draft_provided_count||0)}, confirmed used ${Number(f.public_draft_used_count||0)}. Confirmed platform replies using this lesson: ${Number(f.public_posted_used_count||0)}.</p>
    ${f.public_latest_case?`<button class="text-button" data-case="${esc(f.public_latest_case)}">Open the public draft using this lesson</button>`:''}
    <p>WhatsApp: supplied ${Number(f.whatsapp_provided_count||0)} · cited ${Number(f.whatsapp_cited_count||0)} · delivered ${Number(f.whatsapp_delivered_count||0)}<br>Local simulated reuse: ${Number(f.whatsapp_simulated_count||0)}</p>
    ${f.whatsapp_latest_reply?`<p>Latest delivered reuse: ${esc(f.whatsapp_latest_reply)}</p>`:''}
    ${f.latest_match?`<button class="text-button" data-case="${esc(f.latest_match)}">Latest match ${esc(f.latest_match)} ↗</button>`:''}
    ${f.share?'<p>Shared via authenticated API</p>':''}
    <div class="case-actions">${f.case_id?`<button class="danger" data-revoke="${esc(f.case_id)}">Reject & revoke reuse</button>`:`<button class="danger" data-shared-revoke="experience:${esc(f.id.replace("SHARED-",""))}">Reject & revoke for both computers</button>`}</div></section>`).join('')||'<section class="card empty">No reviewed lessons yet. Open a completed complaint and use Teach future replies to add one.</section>';
renderKnowledge();renderAdmin();
$('resources').innerHTML=`<p>${data.condos.length} properties · ${data.tenants.length} verified tenants · ${data.records?.length||0} verified support records</p>`+data.condos.map(c=>`<p><b>${esc(c.id)}</b> — ${esc(c.name)} · ${esc(c.needs_review?'Re-enter verified support guidance':c.rules)}</p>`).join('');
const outcomes=data.reports.reply_outcomes||{};
const unchanged=outcomes.ai_drafts_sent
    ? `${outcomes.ai_drafts_unchanged} of ${outcomes.ai_drafts_sent} (${Math.round(100*outcomes.ai_drafts_unchanged/outcomes.ai_drafts_sent)}%)`
    : 'No reviewed AI drafts sent yet';
$('reports').innerHTML=`<h3>Complaint outcomes</h3><ul><li>Staff replies sent: ${outcomes.staff_replies||0}</li><li>AI drafts sent without edits: ${unchanged}</li><li>Distinct cases reopened after a reply: ${outcomes.reopened_after_reply||0}</li></ul><p class="muted">Counts start with this update. Reopened cases had previously been answered, verified or closed. Writing clarity scores are shown separately in Self-learning.</p><p>Human handovers: <b>${data.reports.human_handoffs||0}</b> · Verified closures: <b>${data.reports.verified_closures||0}</b></p><div class="report-bars">${Object.entries(data.reports.categories||{}).map(([k,n])=>`<div><span>${esc(k.replaceAll('_',' '))}</span><meter min="0" max="${Math.max(1,data.cases.length)}" value="${n}"></meter><b>${n}</b></div>`).join('')}</div>`;
renderDatabase();document.querySelectorAll('[data-admin]').forEach(e=>e.hidden=data.operator.role!=='ADMIN');
$('syncMemory').hidden=data.operator.role!=='ADMIN'||data.readiness.hosted;
$('activityList').innerHTML=data.audit.map(a=>`<div class="activity-item"><span class="activity-dot">·</span><div><small>${esc(a.entity)}</small><br><strong>${esc(a.action)}</strong><p>${esc(a.detail)}</p></div><time>${esc(new Date(a.created_at).toLocaleString())}</time></div>`).join('')||'<p class="empty">No activity recorded.</p>';
}
function renderDatabase(){
const storage=data.storage||{};$('chooseDatabase').disabled=!storage.can_choose;
$('databaseLocation').innerHTML=`<p class="source-text"><b>Current file</b><br>${esc(storage.active||'Unavailable')}</p>${storage.restart_required?`<div class="verification"><b>Selected for next launch</b><p class="source-text">${esc(storage.selected)}</p><p>Restart the app to open the selected database. The current file is still in use.</p></div>`:''}`;
const query=$('recordSearch').value.toLowerCase();
const groups=[['Properties',['Reference','Name','Verified support guidance'],data.condos.map(c=>[c.id,c.name,c.needs_review?'Re-enter verified support guidance':c.rules])],['Tenants',['Reference','Property / unit','Verified by','Evidence reference'],data.tenants.map(t=>[t.id,t.condo_id+' / '+t.unit_ref,t.verified_by,t.evidence])],['Support context',['Reference','Tenant','Source reference','Verified context'],(data.records||[]).map(r=>[r.id,r.tenant_id,r.source,r.text])]];
$('databaseRecordCount').textContent=`${data.condos.length} properties · ${data.tenants.length} verified tenants · ${(data.records||[]).length} support records`;
$('databaseRecords').innerHTML=groups.map(([name,columns,items])=>{const visible=items.filter(row=>row.join(' ').toLowerCase().includes(query));return `<section class="saved-record-group"><h3>${name} <small>${visible.length} of ${items.length}</small></h3><div class="table-scroll"><table class="record-table"><thead><tr>${columns.map(c=>`<th>${esc(c)}</th>`).join('')}</tr></thead><tbody>${visible.map(row=>`<tr>${row.map(cell=>`<td>${esc(cell)}</td>`).join('')}</tr>`).join('')||`<tr><td colspan="${columns.length}" class="empty">No matching records.</td></tr>`}</tbody></table></div></section>`;}).join('');
}
async function refresh(watchedCase){
    const snapshot=await request('status');
    if(snapshot.operator.role==='ADMIN')snapshot.users=(await request('users')).users;
    if(watchedCase && (busy||caseEdited||!$('caseDialog').open||selected!==watchedCase.id))return;
    const pending=caseWorkState(watchedCase);
    data=snapshot;
    render();
    if(watchedCase){
        const current=data.cases.find(c=>c.id===watchedCase.id);
        if(current && (current.revision!==watchedCase.revision || caseWorkState(current)!==pending)){
            renderDetail($('caseAssessment').open);
        }
    }
    if($('notice').textContent===connectionLostMessage){
        $('notice').textContent='';
        $('notice').hidden=true;
    }
}
function openLinkedCase(){
    const id=new URLSearchParams(location.search).get('case');
    if(!id||linkedCaseHandled)return;
    linkedCaseHandled=true;navigate('cases');
    if(data.cases.some(c=>c.id===id))openCase(id);
    else notice('That case is not available in this workspace.',true);
}
let caseEdited=false;
$('caseDetail').addEventListener('input',()=>{caseEdited=true;});
function openCase(id){const wa=data.whatsapp?.threads?.find(t=>t.case_id===id);if(wa){navigate('whatsapp');window.dispatchEvent(new CustomEvent('belive:whatsapp-open',{detail:wa.id}));return;}selected=id;renderDetail();$('caseDialog').showModal();}
function caseIsTerminal(c){return ['CLOSED','VERIFIED','ANSWERED','SKIPPED'].includes(c?.status);}
function followupNeedsCheck(c,snapshot=data){
    return Boolean(c?.public_followup_assessment_pending&&!caseIsTerminal(c)
        &&(c.automation_paused||c.public_followup_assessment?.status==='FAILED')
        &&!(snapshot.tasks||[]).includes('ai-'+c.id));
}
function assessmentPending(c,snapshot=data){
    if(!c||caseIsTerminal(c))return false;
    if(c.public_followup_assessment_pending)return !followupNeedsCheck(c,snapshot);
    return (snapshot.tasks||[]).includes('ai-'+c.id) ||
        (!c.analysis&&!['HIGH','CRITICAL'].includes(c.severity)&&
            (['AI_PENDING','AWAITING_CONTACT'].includes(c.status)||c.ai_assistance_pending));
}
function publicDraftPending(c){
    if(c?.public_followup_assessment_pending)return assessmentPending(c);
    return Boolean(c&&!caseIsTerminal(c)&&['QUEUED','RUNNING'].includes(c.public_reply_job?.status));
}
function autoSendPending(c){
    return Boolean(c?.public_reply?.automatic&&['SENDING','PENDING'].includes(c.public_reply.status)&&c.public_reply.stage!=='WAIT_CONTAINER');
}
function caseWorkState(c){return JSON.stringify([Boolean(assessmentPending(c)),c?.public_reply?.status,c?.public_reply_job?.status,c?.public_reply_job?.current_input,c?.public_reply_job?.error,c?.public_followup_assessment_pending,c?.public_followup_assessment?.status,c?.public_followup_latest_id]);}
function publicLearningEvidence(preview){
    const supplied=preview.learning_provided||{},used=preview.learning_used||{};
    const experiences=used.experience_ids||[],tips=used.writing_tip_ids||[];
    const suppliedCount=(supplied.experience_ids||[]).length+(supplied.writing_tip_ids||[]).length;
    const evidence=used.evidence||[];
    return `<div class="public-learning-evidence" data-public-learning><p><strong>Reviewed guidance used:</strong> ${experiences.length} approved case lesson(s), ${tips.length} writing tip(s).</p>
        <p class="muted">${suppliedCount} matched item(s) were provided. Use is counted only when a separate review confirms it in this draft.</p>
        ${evidence.length?`<details><summary>See the lesson used in this reply</summary>${evidence.map(item=>{
            const source=[...(data.learning_experiences||[]),...(data.reply_learning||[])].find(x=>x.id.replace(/^SHARED-/,'')===item.id.replace(/^SHARED-/,''));
            const sample=(preview.learning_sources||[]).find(x=>x.id===item.id)?.sample_data;
            return `<article class="record-card"><p><strong>${item.kind==='WRITING_TIP'?'Approved writing tip':'Approved case lesson'}</strong>${sample?' · SAMPLE / TEST':''}</p><p class="muted">${esc(item.id)}</p><blockquote>${esc(item.quote)}</blockquote><p>${esc(item.reason)}</p>${source?.case_id?`<button type="button" class="text-button" data-case="${esc(source.case_id)}">Open the source case</button>`:''}</article>`;
        }).join('')}<p class="muted">This reuses reviewed guidance. It does not retrain the model or prove customer satisfaction.</p></details>`:''}
        ${!evidence.length?`<p class="muted">${esc(used.explanation||'No reviewed lesson use was confirmed in this draft.')}</p>`:''}</div>`;
}
function answeredAutomatically(c){
    return c.public_reply?.automatic===true&&c.public_reply.status==='POSTED'
        &&!c.public_followups?.length&&!c.public_followup_assessment_pending&&c.source_versions?.length===1;
}
function complaintNextStep(c){
    if(!c.tenant_id&&followupNeedsCheck(c))return 'Select "Check latest reply" under Public reply. Staff keep control of the case and nothing is posted.';
    if(c.public_test_fixture)return 'Inspect the assessment, sample guidance and draft below. Registered fictional collection test; reply stays draft-only and cannot become an approved customer lesson.';
    if(c.test_only)return 'Inspect the assessment and draft below. This is an own-account test; its AI reply cannot be posted or saved as a customer lesson.';
    if(c.entrypoint==='PUBLIC_SOURCE'&&!['CLOSED','SKIPPED','VERIFIED','ANSWERED'].includes(c.status)){
        if(autoSendPending(c))return 'BeLive is checking the approved SIMPLE reply with the original platform. Wait for confirmation.';
        if(answeredAutomatically(c))return 'The platform confirmed the automatic SIMPLE reply. Check for a customer follow-up before replying again.';
        if(c.public_reply?.automatic&&c.public_reply.status==='UNKNOWN')return 'Check the original platform before taking any further action. Delivery is unconfirmed.';
        if(assessmentPending(c))return 'Hermes is assessing this complaint, then it will prepare a public reply automatically.';
        if(publicDraftPending(c))return 'Hermes is preparing the reply automatically. It will appear below when ready.';
        if(c.public_preview_current)return 'Read or edit the draft below, then choose Send reply to post it to the original platform. Any maintenance or staff work remains open.';
        if(['FAILED','STALE'].includes(c.public_reply_job?.status))return 'The automatic draft did not finish. Read the error below and choose Retry draft.';
    }
    if(c.status==='FOLLOW_UP'&&c.staff_followup)return 'Staff follow-up is still open. Record the next update or resume handling. Close only after checking the outcome. This is not a wait for customer feedback and will not close automatically after 7 days.';
    if(c.status==='FOLLOW_UP')return c.tenant_resolution?.resolved
        ?'The customer confirmed the issue is resolved. Record the outcome, check the confirmation, then close the complaint.'
        :'Wait for the customer to confirm the outcome. Reply here if they have questions.';
    const steps={
        HUMAN_REVIEW:'Read the conversation, then choose Take ownership to handle this complaint.',
        IN_PROGRESS:c.can_contact_customer
            ?'Send a reply below. When the work is done, record the outcome and choose Mark handled · ask customer to confirm.'
            :'Record your next action and choose Continue follow-up to keep this complaint open. Close only once staff has verified the outcome.',
        VERIFIED:'Review the outcome and outstanding work, then close the case.',
        CLOSED:c.closure_reason==='CUSTOMER_INACTIVE'?'Closed because the customer did not reply. Resolution was not confirmed. The customer can reopen from Track complaint.':'Save reusable guidance under Teach future replies if this complaint has a useful lesson.',
        AI_PENDING:'AI is checking the complaint. Acknowledge it if staff needs to take over.',
        AWAITING_CONTACT:'Review the source and check whether the customer has contacted BeLive.',
        ANSWERED:'The customer accepted the informational answer.',
        SKIPPED:'This case was marked outside the support queue.'
    };
    return steps[c.status]||'Review the conversation and the latest case activity.';
}
const caseActivityLabels = {PUBLIC_SOURCE_EDITED:'Original Facebook comment updated',PUBLIC_SOURCE_EDIT_REOPENED:'Reopened after a Facebook edit',PUBLIC_SOURCE_EDIT_CONFLICT:'Edited comment needs staff review',ACKNOWLEDGE:'Staff took ownership', ESCALATED:'Escalated after waiting for staff',PUBLIC_FOLLOWUP_RECORDED:'Customer follow-up recorded',PUBLIC_FOLLOWUP_COLLECTED:'Customer reply collected automatically',PUBLIC_FOLLOWUP_UPDATED:'Edited customer reply collected',PUBLIC_SOURCE_AUTHOR_CONFIRMED:'Original author and thread confirmed',PUBLIC_FOLLOWUP_REOPENED:'Customer reply reopened this complaint',PUBLIC_FOLLOWUP_RETAINED_CLOSED:'Reply saved without reopening the case',PUBLIC_FOLLOWUP_ASSESSMENT_COMPLETED:'Latest customer reply checked',PUBLIC_FOLLOWUP_ASSESSMENT_FAILED:'Latest reply needs staff review',PUBLIC_FOLLOWUP_ASSESSMENT_STALE:'A newer customer reply needs assessment'};
function renderDetail(keepAssessmentOpen=false){
const c=data.cases.find(c=>c.id===selected);if(!c)return;
caseEdited=false;
const active=!['CLOSED','SKIPPED','ANSWERED'].includes(c.status);
const checking=assessmentPending(c);
const exampleIds=c.analysis?.learning_used?.example_ids||[];
const approvedReplies=(data.examples||[]).filter(example=>exampleIds.includes(example.id));
const publicSource=!c.tenant_id&&c.entrypoint==='PUBLIC_SOURCE'&&['GOOGLE','FACEBOOK','THREADS'].includes(c.platform);
const preview=c.public_reply_preview?.source_version===c.source_versions.at(-1)?c.public_reply_preview:null;
const followupPending=Boolean(c.public_followup_assessment_pending&&!caseIsTerminal(c)),followupAssessment=c.public_followup_assessment||{};
const previewCurrent=Boolean(preview&&c.public_preview_current&&!followupPending);
const manualCheck=publicSource&&followupNeedsCheck(c);
const priorityCase=['HIGH','CRITICAL'].includes(c.severity);
const canPreview=active&&c.status!=='VERIFIED'&&c.analysis?.report_type==='COMPLAINT'
    &&c.analysis.relevance==='SUPPORT'&&!c.analysis.uncertainty;
const draftJob=c.public_reply_job||{},draftPending=publicDraftPending(c);
const platformName=({GOOGLE:'Google',FACEBOOK:'Facebook',THREADS:'Threads'})[c.platform]||c.platform;
const posting=c.public_posting||{ready:false,reason:'Connect company access for this platform before sending.'};
const posted=c.public_reply||c.google_reply;
const autoAnswered=answeredAutomatically(c)||autoSendPending(c);
const urgencyReason=c.severity==='CRITICAL'?'Immediate safety concern. Staff handles this case directly.'
    :c.severity==='HIGH'?'AI flagged this for urgent review. Staff confirms the urgency and decides how to respond.'
    :c.severity==='MEDIUM'?'The issue needs staff investigation or action.'
    :c.severity==='LOW'?'Routine issue. Approved guidance may be used when all reply checks pass.':'Awaiting severity assessment.';
let actions='';
if(['AI_PENDING','AWAITING_CONTACT','HUMAN_REVIEW'].includes(c.status))actions+='<button class="primary" data-act="acknowledge">Take ownership</button>';
if(c.status==='FOLLOW_UP'&&c.automatic_answer&&!c.owner)actions+='<button data-act="acknowledge">Take ownership</button>';
if(c.status==='IN_PROGRESS'&&c.can_contact_customer)actions+='<button class="primary" data-act="followup">Mark handled · ask customer to confirm</button>';
if(c.status==='FOLLOW_UP'&&!c.staff_followup&&(c.tenant_resolution?.resolved||c.tenant_id))actions+='<label><input id="caseResolutionConfirmed" type="checkbox"> I checked the customer confirmation and resolution evidence.</label><button class="primary" data-act="verify_close">Close complaint</button>';
if(c.status==='IN_PROGRESS'&&!c.can_contact_customer)actions+='<label><input id="caseResolutionConfirmed" type="checkbox"> I checked the evidence and confirmed the outcome.</label><button class="primary" data-act="verify_staff_close">Close complaint</button>';
if(c.status==='VERIFIED')actions+='<button class="primary" data-act="close">Close complaint</button>';
if(['IN_PROGRESS','FOLLOW_UP','VERIFIED'].includes(c.status)&&c.owner)actions+='<button data-act="staff_followup">Continue follow-up</button>';
if(c.status==='FOLLOW_UP'&&c.staff_followup){
    actions+='<button data-act="acknowledge">Resume handling</button>';
    if(c.can_contact_customer)actions+='<button class="primary" data-act="followup">Mark handled · ask customer to confirm</button>';
    else actions+='<label><input id="caseResolutionConfirmed" type="checkbox"> I checked the evidence and confirmed the outcome.</label><button class="primary" data-act="verify_staff_close">Close complaint</button>';
}
if(!active)actions+='<button data-act="reopen">Reopen for staff</button>';
$('caseDetail').innerHTML=`<div class="dialog-heading"><div><span class="eyebrow">${esc(c.id)}</span><h2>${esc(c.title)}</h2></div><button data-close="caseDialog" aria-label="Close case">×</button></div>
<div class="case-tags">${pill(c.status)}${pill(level(c))}${pill(c.category)}</div><p>${esc(urgencyReason)}</p>${c.staff_destination?`<p><strong>Assigned team</strong> ${esc(c.staff_destination)}</p>`:''}
<section class="case-next-step"><h3>Next step</h3><p>${esc(complaintNextStep(c))}</p></section>
${c.platform==='FACEBOOK'||['THREADS_OWN_REPLY','THREADS_OWN_REPLY_TEST'].includes(c.public_source_kind)?`<p><strong>${esc(publicSourceName(c))}</strong></p>${publicSourceNotice(c)}`:''}
${publicSourceLink(c)}
${c.entrypoint==='TENANT_WEBSITE'? `<section class="case-section"><h3>Reported rental location</h3><p>${c.reported_location ? esc([c.reported_location.property,c.reported_location.unit].filter(Boolean).join(' · ')) : 'Location was not provided.'}</p>${c.reported_location?.address?`<p>${esc(c.reported_location.address)}</p>`:''}</section>` : ''}
<section class="case-section"><h3>Conversation</h3>${chat(c.conversation)}<p class="muted">Only published messages are shown to the tenant.</p></section>
<details class="case-section" id="caseAssessment" ${publicSource||checking||keepAssessmentOpen?'open':''}><summary>AI assessment</summary>
${checking?'<p role="status">Assessment is running in the background. This case updates automatically.</p>':''}
<p><b>Message:</b> ${esc(c.analysis?.report_type==='COMPLAINT'?'Complaint':c.analysis?.report_type==='ENQUIRY'?'Support question':c.analysis?.report_type==='NON_SUPPORT'?'Not a support request':'Awaiting check')} · <b>Staff destination:</b> ${esc(c.staff_destination||data.routing?.departments?.[c.category]||'Support team')}</p>
${agentTrace(c)}
${c.analysis?.decision_details?`<details><summary>Decisions assessment</summary><p>GPT-6 Luna checked the message type, topic and urgency.</p>${c.analysis.decision_details.answers.map(answer=>`<p><b>${esc(({message_type:'Message type',category:'Topic',severity:'Urgency'})[answer.name])}</b> ${esc(({LOW:'SIMPLE',MEDIUM:'MODERATE',CRITICAL:'HIGH'})[answer.choice]||answer.choice)} · ${Math.round((answer.probabilities.find(p=>p.value===answer.choice)?.probability||0)*100)}% model estimate</p>`).join('')}<p>${c.analysis.decision_details.uncertain?'The choices need staff review.':'BeLive applies its knowledge and staff-routing rules after this assessment.'}</p></details>`:''}
${c.analysis?`<p>${esc(c.analysis.summary)}</p><p><b>AI suggestion:</b> ${esc(c.analysis.plan||'Staff handling required')}</p><p class="muted">Writing examples provided to the initial support reply: ${c.analysis.learning_used?.count||0}</p>`:checking?'':'<p>No AI assessment recorded.</p>'}
${approvedReplies.length?`<details class="case-section"><summary>Approved replies sent to the agent</summary>
    ${approvedReplies.map(example=>`<div class="record-card"><p class="source-text">${esc(example.text)}</p>
    <button class="text-button" data-case="${esc(example.case_id)}">Source case ${esc(example.case_id)} ↗</button></div>`).join('')}
</details>`:''}
${c.review_reason?`<p class="verification">${esc(c.review_reason)}</p>`:''}
${!checking&&!manualCheck&&active&&!priorityCase&&!['FOLLOW_UP','VERIFIED'].includes(c.status)?`<button data-analyse="${c.id}">Retry assessment</button>`:''}
</details>
<details class="case-section" id="caseSourceEvidence"><summary>Source evidence and activity</summary><p>${esc(c.description)}</p><p>Platform ${esc(c.platform)} · Saved versions ${esc(c.source_versions.join(', '))}</p>${c.platform==='GOOGLE'&&c.entrypoint==='PUBLIC_SOURCE'?`<label>Individual Google review link<input id="caseReviewLink" type="url" maxlength="2000" value="${esc(c.review_url||'')}"></label><p class="muted">In Google Maps, select Share on the review itself and copy its link.</p><button type="button" data-save-review-link>Save review link</button>`:''}${c.analysis?`<p>Exact source quote: ${esc(c.analysis.evidence)}</p>`:''}${(c.analysis?.record_refs||[]).map(r=>`<p><b>${esc(r.id)} · v${r.version}</b> ${esc(r.source)}<br>${esc(r.text)}</p>`).join('')}${(c.activity||[]).map(a=>`<p><b>${esc(caseActivityLabels[a.action] ?? a.action)}</b> · ${esc(new Date(a.created_at).toLocaleString())}<br>${esc(a.detail)}</p>`).join('')}</details>
${publicSource?`<section class="case-section"><h3>Public reply</h3>
       ${posted?.automatic?`<div role="status" class="${posted.status==='POSTED'?'verification':'muted'}">
           <strong>${esc(platformName)} · Automatic SIMPLE reply · ${esc(posted.status)}</strong>
           ${posted.status==='POSTED'?`<p class="source-text">${esc(posted.text)}</p>${posted.posted_at?`<small>${esc(new Date(posted.posted_at).toLocaleString())}</small>`:''}`:'<p>Automatic posting is unconfirmed. Check the original source before sending another reply.</p>'}
           <p>${esc(posted.detail)}</p>
       </div>`:''}
       ${autoAnswered?'':`
       <p class="muted">${manualCheck?'Earlier wording is held until the latest reply is checked.':!active||c.status==='VERIFIED'?'This case is no longer open for public replies.':!canPreview&&!checking?'Staff review is required before a public draft can be prepared.':c.public_test_fixture?'Hermes prepares this registered fictional collection draft automatically. You can inspect its sample guidance here; the reply stays draft-only.':c.test_only?'Hermes prepares this test draft automatically after assessment. You can inspect it here; sending is disabled for own-account test cases.':`Hermes prepares the draft automatically after assessment. Read or edit it, then press Send reply to post to the original ${esc(platformName)} item.`}</p>
       ${manualCheck?`<p class="${followupAssessment.status==='FAILED'?'error':'verification'}" role="status">${followupAssessment.status==='FAILED'?esc(followupAssessment.error||'The latest check failed.'): 'The customer reply is saved. Automatic assessment is paused for this case.'}</p>
       <button type="button" class="primary" data-analyse="${esc(c.id)}">Check latest reply</button>
       <p class="muted">${priorityCase?'Staff handle this urgent case. The check skips troubleshooting.':'This checks only the latest customer reply.'} Nothing is posted.</p>`
       :followupPending?`<p class="verification" role="status">${priorityCase?'Checking the latest reply for staff handling.':'A new customer reply is saved on this case. Hermes will check it before preparing the next draft.'}</p>`:''}
       ${draftPending&&!followupPending?`<p class="verification" role="status">${draftJob.status==='RUNNING'?'Hermes is preparing your reply. It will appear here automatically.':'Your reply is queued. Hermes will prepare it automatically.'}</p>`:''}
       ${!followupPending&&['FAILED','STALE'].includes(draftJob.status)?`<p class="error" role="status">${esc(draftJob.error||'The automatic draft did not finish. You can retry below.')}</p>`:''}
       ${preview&&!previewCurrent?`<details><summary>Earlier saved draft</summary><p>This is an earlier draft. Hermes uses the current assessment and customer details for the next version.</p><p>${esc(preview.text)}</p></details>`:''}
       ${previewCurrent?`<label>Reply to ${esc(platformName)}${c.platform==='THREADS'?' · maximum 500 characters':''}<textarea id="publicReplyText" maxlength="3000">${esc(preview.text)}</textarea></label><small>Generated by ${esc(preview.agent)}</small>${publicLearningEvidence(preview)}`:canPreview&&!draftPending&&!followupPending?'<p>The tailored reply will appear here once the complaint assessment and draft checks finish.</p>':''}
       ${canPreview?`<div class="case-actions">${c.test_only?'':`<button type="button" class="primary" data-send-public="${esc(c.id)}" ${posting.ready&&previewCurrent&&!draftPending?'':'disabled'}>Send reply to ${esc(platformName)}</button>`}${!followupPending&&['FAILED','STALE'].includes(draftJob.status)&&!draftPending?`<button type="button" data-public-preview="${esc(c.id)}">Retry draft</button>`:''}</div>${c.test_only?'':'<p class="muted">Pressing Send reply approves this exact text for public posting on '+esc(platformName)+'. Preparing or editing a draft does not send it.</p>'}<p class="muted">${esc(posting.reason)}</p>`:''}
       `}
       ${posted&&!posted.automatic?`<p role="status"><strong>${esc(platformName)} reply: ${esc(posted.status)}</strong> · ${esc(posted.detail||'Check the original source for delivery details.')}</p>${posted.reply_url&&/^https:\/\//.test(posted.reply_url)?`<a href="${esc(posted.reply_url)}" target="_blank" rel="noopener noreferrer">Open posted reply</a>`:''}`:''}
       ${(c.public_followups||[]).length?`<details><summary>Customer follow-ups (${c.public_followups.length})</summary>${c.public_followups.map(item=>`<p class="muted">${item.provenance==='OFFICIAL_API_PUBLIC_FOLLOWUP'?'Collected automatically from '+esc(platformName):'Recorded by staff'} · ${esc(new Date(item.created_at).toLocaleString())}</p><p>${esc(item.text)}</p>${item.source_url?`<a href="${esc(item.source_url)}" target="_blank" rel="noopener noreferrer">Open observed reply</a>`:''}`).join('')}</details>`:''}
       ${canPreview?`<details><summary>Add a reply manually (fallback)</summary><label>Customer's latest reply<textarea id="publicFollowupText" maxlength="3000" placeholder="Paste the reply from the original conversation, including any brand, exact model, display code and checks already tried."></textarea></label><label>Link to that reply (optional)<input id="publicFollowupLink" type="url" maxlength="2000"></label><p class="muted">Connected Facebook and Threads scans attach verified same-author replies automatically. Use this fallback when a reply cannot be matched. Hermes checks the saved answer and prepares the next draft.</p><button type="button" data-add-followup data-public-preview="${esc(c.id)}" ${draftPending?'disabled':''}>Update draft with this answer</button></details><details ${autoAnswered?'hidden':''}><summary>More reply options</summary><button type="button" data-public-preview="${esc(c.id)}" ${draftPending||followupPending?'disabled':''}>Rewrite reply</button>${previewCurrent&&!autoAnswered?'<button type="button" data-copy-public-reply>Copy reply</button>':''}${c.platform==='GOOGLE'?'<label><input id="googleReplyReplace" type="checkbox"> Replace an existing company reply on this Google review</label>':''}</details>`:''}
       ${previewCurrent&&preview.research_state?`<p class="muted">${esc(({NEEDS_DETAILS:'The draft asks for the missing device details, such as its exact model or display code.',NO_RELIABLE_SOURCE:'Safe, applicable manufacturer guidance could not be confirmed. The draft follows up without guessing a fix.',RESEARCH_READY:'Official manufacturer evidence was checked for this draft.',STAFF_ONLY:'Urgent safety concern: routine troubleshooting is paused.'})[preview.research_state]||'')}</p>`:''}
       ${previewCurrent&&(preview.sources||[]).length?`<details open><summary>Manufacturer sources used</summary>${preview.sources.map(source=>`<p><a href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${esc(source.title)}</a></p>`).join('')}</details>`:''}
       ${previewCurrent&&(preview.checked_sources||[]).length?`<details><summary>Sources checked</summary>${preview.checked_sources.map(source=>`<p><a href="${esc(source.url)}" target="_blank" rel="noopener noreferrer">${esc(source.title)}</a></p>`).join('')}</details>`:''}
     </section>`:`<section class="case-section"><h3>Reply to customer</h3>${c.conversation?.length? `<div class="muted"><strong>Latest customer message</strong><p>${esc([...c.conversation].reverse().find(m=>['TENANT','REPORTED_ISSUE'].includes(m.sender))?.text||'')}</p></div>`:''}${c.automatic_answer?'<p class="verification">Hermes has replied automatically. Staff can take ownership if further help is needed.</p>':'<p>Review or edit the reply, then send it directly to the customer’s private conversation.</p>'}<label>Reply<textarea id="caseDraft" maxlength="2500" ${!active?'readonly':''}>${esc(c.draft)}</textarea></label>${active?'<label><input id="caseConfirmed" type="checkbox"> I reviewed this reply.</label><div class="case-actions"><button class="primary" data-act="send_reply">Send reply</button></div>':''}</section>`}
<section class="case-section" data-handling><h3>Case progress</h3>${c.tenant_resolution?`<p>Customer feedback: ${c.tenant_resolution.resolved?'Confirmed resolved':'Still unresolved'}</p><p>${esc(c.tenant_resolution.note)}</p>`:''}
<p class="muted">${c.owner?'Handled by '+esc(c.owner):'No staff owner yet.'}</p><label>Internal note / work completed<textarea id="caseNote" maxlength="2000" placeholder="Describe the work or evidence (at least 8 characters). This note is private."></textarea></label>
<label>Next follow-up / action deadline (optional)<input id="caseDue" type="datetime-local" value="${localDateTime(c.action_due)}" ${!active?'disabled':''}></label><p class="muted">Continue follow-up saves your internal update and keeps this complaint open. If no date is chosen, the next check is due in 24 hours. This does not send a customer message or post a public reply.</p>
<div class="case-actions">${actions}</div>
${c.status==='FOLLOW_UP'&&!c.staff_followup&&!c.tenant_resolution?.resolved?'<p class="muted">Waiting for the customer. They can open Track complaint in their original browser and choose Issue resolved or Still unresolved.</p>':''}
${c.auto_close_at?`<p class="muted">No reply by ${esc(new Date(c.auto_close_at).toLocaleString())}: closes automatically with an unconfirmed outcome. The customer can reopen later.</p>`:''}
${c.verification?`<p class="verification">Resolution evidence: ${esc(c.verification)}</p>`:''}
</section>
<details class="case-section" data-more><summary>More options · internal notes and classification</summary><button id="reloadCase">Refresh case</button>
${active?`<div class="form-grid"><label>Category<select id="staffCategory">${Object.keys(data.reports.categories).map(k=>`<option value="${k}" ${k===c.category?'selected':''}>${esc(k.replaceAll('_',' '))}</option>`).join('')}</select></label><label>Complaint level<select id="staffSeverity">${['LOW','MEDIUM','HIGH','CRITICAL'].map(k=>`<option value="${k}" ${k===c.severity?'selected':''}>${k==='LOW'?'SIMPLE':k==='MEDIUM'?'MODERATE':k==='CRITICAL'?'HIGH — immediate danger':'HIGH'}</option>`).join('')}</select></label></div><button data-act="assess">Save staff assessment</button>`:''}
<div class="case-actions"><button data-act="plan" ${!active?'disabled':''}>Save next action</button><button data-act="note">Add private note</button></div>
<p class="muted">These actions use the internal note and deadline above.</p>
${c.status==='FOLLOW_UP'?'<button data-act="reassess">Return to Needs staff</button>':''}
${(data.workorders||[]).filter(w=>w.case_id===c.id).map(w=>`<p>${esc(w.department)} · ${esc(w.description)} · ${esc(w.status)} ${w.status==='OPEN'?`<button data-workorder="${w.id}">Record completion</button>`:''}</p>`).join('')}
</details>
${!c.test_only&&c.status==='CLOSED'&&c.closure_reason!=='CUSTOMER_INACTIVE'?'<section class="case-section"><h3>Teach future replies</h3><label>Reply as the customer should see it<textarea id="correctedExample" maxlength="2000" placeholder="Write directly to the customer. For example: Please tell us when the connection drops."></textarea></label><label>General question this answers (for public reuse)<input id="publicLessonQuestion" maxlength="240"></label><label><input id="publishPublicLesson" type="checkbox"> I reviewed this as general guidance safe for any customer. It contains no private, property-specific or account information.</label><label><input id="shareExample" type="checkbox"> Allow this style example through the protected shared-memory API</label><div class="case-actions"><button data-feedback="APPROVED">Use saved wording as a lesson</button><button data-feedback="CORRECTED">Save corrected lesson</button><button data-feedback="REJECTED">Reject lesson</button></div></section>':''}
<p id="caseError" role="alert" class="error"></p>`;}


function formData(form){const p=Object.fromEntries(new FormData(form));form.querySelectorAll('[type="checkbox"]').forEach(e=>p[e.name]=e.checked);return p;}
function bindForm(id,route,convert=p=>p){$(id).onsubmit=async e=>{e.preventDefault();try{const value=await run(route,convert(formData(e.target)));if(id==='intakeForm'){$('intakeDialog').close();openCase(value.id);}else e.target.reset();}catch(err){const el=e.target.querySelector('.form-error');if(el)el.textContent=err.message;notice(err.message,true);}};}
bindForm('intakeForm','intake');bindForm('tenantForm','tenant');bindForm('recordForm','record');bindForm('sourceForm','source',p=>{
    const source={...p,resource:p.platform==='THREADS'?'me/threads':p.resource.trim(),lookback_days:Number(p.lookback_days||30),enabled:true};
    const saved=data.sources.find(item=>item.platform===p.platform&&item.resource===source.resource);
    if(saved)source.id=saved.id;
    return source;
});bindForm('condoForm','condo');
const sourceForm=$('sourceForm');
const sourcePlatform=sourceForm.elements.platform;
const sourceResource=sourceForm.elements.resource;
const sourceLookback=sourceForm.elements.lookback_days;
let enteredSourceResources={};
let enteredSourceHistory={};
function updateSourceFields(){
    const threads=sourcePlatform.value==='THREADS';
    const facebook=sourcePlatform.value==='FACEBOOK';
    const platform=sourcePlatform.value;
    const saved=data.sources.find(item=>item.platform===platform&&(!threads||item.resource.endsWith('/threads')))
        ||data.sources.find(item=>item.platform===platform);
    if(!threads&&!enteredSourceResources[platform]&&saved)enteredSourceResources[platform]=saved.resource;
    if(enteredSourceHistory[platform]===undefined&&saved)enteredSourceHistory[platform]=saved.lookback_days||30;
    $('sourceResourceLabel').hidden=threads;
    $('sourceThreadsNote').hidden=!threads;
    $('sourceFacebookNote').hidden=!facebook;
    $('sourceFacebookLookbackLabel').hidden=false;
    sourceLookback.required=true;
    sourceLookback.disabled=false;
    sourceLookback.value=String(enteredSourceHistory[platform]??30);
    $('sourceHistoryHelp').textContent='1–365 days; default 30. '+(threads
        ?'For recent account posts and replies. A selected-post source keeps its parent target and filters its replies by these days.'
        :facebook?'For recent Page posts and comments. A selected-post source keeps its parent target and filters its comments by these days.'
            :'For reviews updated through the Google Business Profile API. Individual review-link imports are unchanged.');
    sourceResource.required=!threads;
    sourceResource.value=threads?'me/threads':enteredSourceResources[sourcePlatform.value]||'';
    sourceResource.placeholder=sourcePlatform.value==='FACEBOOK'?'PAGE_ID/feed or POST_ID/comments':'accounts/123/locations/456';
}
sourceResource.addEventListener('input',()=>{enteredSourceResources[sourcePlatform.value]=sourceResource.value;});
sourceLookback.addEventListener('input',()=>{enteredSourceHistory[sourcePlatform.value]=sourceLookback.value;});
sourcePlatform.addEventListener('change',updateSourceFields);
sourceForm.addEventListener('reset',()=>{
    enteredSourceResources={};
    enteredSourceHistory={};
    queueMicrotask(updateSourceFields);
});
updateSourceFields();
$('discoveryPlatform').onchange=renderDiscoveries;
$('sourceScheduleForm').onsubmit=async event=>{
    event.preventDefault();
    try{await run('source_schedule',{minutes:Number($('scanInterval').value)});}
    catch(error){notice(error.message,true);}
};
$('scanAllSources').onclick=async()=>{
    const button=$('scanAllSources');
    button.disabled=true;
    button.textContent='Collecting…';
    try{
        await request('scan-all',{});
        await refresh();
    }catch(error){
        renderDiscoveries();
        notice(error.message,true);
    }
};
const reviewChromeSignIn=$('reviewChromeSignIn');
if(reviewChromeSignIn)reviewChromeSignIn.onclick=async()=>{
    const status=$('reviewBatchStatus');
    reviewChromeSignIn.disabled=true;
    try{
        await request('review-chrome-sign-in',{});
        status.textContent='Sign in on the separate Google Chrome window. Close that window when finished, then collect reviews.';
    }catch(error){
        status.textContent=error.message;
    }finally{
        reviewChromeSignIn.disabled=false;
    }
};
const reviewBatchForm=$('reviewBatchForm');
if(reviewBatchForm)reviewBatchForm.onsubmit=async event=>{
    event.preventDefault();
    const status=$('reviewBatchStatus');
    const results=$('reviewBatchResults');
    results.replaceChildren();
    status.textContent='Reading public reviews in Chrome…';
    try{
        const batch=await run('import-review-batch',{links:formData(reviewBatchForm).links});
        if(!batch.created.length&&!batch.duplicates.length){
            status.textContent='No written 1–2 star reviews were found in the cards the collector loaded. You can paste individual review Share links here.';
            return;
        }
        status.textContent=batch.created.length+' saved · '+batch.duplicates.length+' already saved'
            +(batch.skipped?' · '+batch.skipped+' unreadable, duplicate or outside 1–2 stars':'')
            +(batch.created.length?'. New cases are queued for assessment.':'.');
        results.innerHTML=[...batch.created,...batch.duplicates].map(id=>
            `<button type="button" data-case="${esc(id)}">Open ${esc(id)}</button>`).join('');
    }catch(error){
        status.textContent=error.message;
    }
};
const reviewImportForm=$('reviewImportForm');
if(reviewImportForm)reviewImportForm.onsubmit=async event=>{
    event.preventDefault();
    const button=reviewImportForm.querySelector('button');
    const status=$('reviewImportStatus');
    button.disabled=true;
    status.textContent='Reading the review from Google Maps…';
    try{
        const result=await run('import-review',{url:formData(reviewImportForm).url});
        status.textContent=result.created?'Review saved. Assessment has started.':'This review is already saved. Opening its existing case.';
        openCase(result.id);
    }catch(error){
        status.textContent=error.message;
    }finally{button.disabled=false;}
};
const publicComplaintForm=$('publicComplaintForm');
if(publicComplaintForm)publicComplaintForm.onsubmit=async event=>{
    event.preventDefault();
    const error=publicComplaintForm.querySelector('.form-error');
    error.textContent='';
    try{
        const result=await run('intake',formData(publicComplaintForm));
        publicComplaintForm.reset();
        navigate('cases');
        openCase(result.id);
    }catch(err){error.textContent=err.message;}
};
for(const [key,value] of Object.entries(labels))$('statusFilter').insertAdjacentHTML('beforeend',`<option value="${key}">${value}</option>`);
$('newCase').onclick=()=>{$('intakeForm').reset();$('intakeDialog').showModal();};$('search').oninput=renderCases;$('statusFilter').onchange=renderCases;$('queueFilter').onchange=renderCases;
$('recordSearch').oninput=renderDatabase;
$('chooseDatabase').onclick=()=>run('select-database',{}).then(r=>notice(r.cancelled?'Database selection cancelled.':r.restart_required?'Database selected for next launch. Restart the app when ready; current records remain in the current file.':'The current database is selected.')).catch(e=>notice(e.message,true));
$('refresh').onclick=()=>refresh().catch(e=>notice(e.message,true));$('tick').onclick=()=>run('tick',{}).catch(e=>notice(e.message,true));$('syncMemory').onclick=()=>run('memory-sync',{}).then(r=>notice(`${r.entries} current example(s) loaded into native Hermes memory.`)).catch(e=>notice(e.message,true));
$('export').onclick=()=>{const url=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));const a=document.createElement('a');a.href=url;a.download='belive-tenant-support.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);};
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;if(b.dataset.close){$(b.dataset.close).close();return;}if(b.dataset.view||b.dataset.go){navigate(b.dataset.view||b.dataset.go);return;}if(b.dataset.case){openCase(b.dataset.case);return;}
try{
if(b.id==='reloadCase'){await run('status');renderDetail($('caseAssessment').open);}
if(b.hasAttribute('data-copy-public-reply')){const reply=$('publicReplyText');if(!reply.value.trim())throw Error('Enter a reply before copying.');try{await navigator.clipboard.writeText(reply.value);notice('Reply copied. Open the original review and post it from the company account. Nothing has been posted by BeLive.');}catch{reply.focus();reply.select();notice('Select the reply and press Ctrl+C to copy it. Nothing has been posted by BeLive.');}}
if(b.dataset.sendPublic){
    const c=data.cases.find(item=>item.id===b.dataset.sendPublic);
    const text=$('publicReplyText')?.value.trim();
    if(!text)throw Error('Wait for the draft, then review the reply before sending.');
    if(c.platform==='THREADS'&&Array.from(text).length>500)throw Error('Threads allows 500 characters. Shorten the edited reply before sending.');
    if(!c.public_preview_current||publicDraftPending(c))throw Error('Wait for the current reply draft before sending.');
    const replace=$('googleReplyReplace')?.checked===true;
    const sendIdentity=JSON.stringify([c.id,text,replace]);
    if(!publicSendKeys.has(sendIdentity))publicSendKeys.set(sendIdentity,crypto.randomUUID());
    const label=b.textContent;b.textContent='Sending reply…';
    try{
        const result=await run('public-reply',{id:c.id,revision:c.revision,text,confirmed:true,replace_existing:replace},publicSendKeys.get(sendIdentity));
        if(result.status==='FAILED')publicSendKeys.delete(sendIdentity);
        renderDetail();
        notice(result.detail||'Reply result recorded. Check the source for public display.',result.status!=='POSTED');
    }finally{b.textContent=label;}
}
if(b.dataset.act){const more=!!b.closest('[data-more]');const c=data.cases.find(c=>c.id===selected);await run('case_action',{id:c.id,revision:c.revision,action:b.dataset.act,note:b.dataset.act==='draft'?$('caseDraft').value:$('caseNote').value,reviewed_reply:['send_reply','publish_response'].includes(b.dataset.act)?$('caseDraft').value:undefined,owner:data.operator.name,category:$('staffCategory')?.value,severity:$('staffSeverity')?.value,due_at:$('caseDue').value?new Date($('caseDue').value).toISOString():null,confirmed:['verify_close','verify_staff_close'].includes(b.dataset.act)?$('caseResolutionConfirmed')?.checked??false:$('caseConfirmed')?.checked??false});renderDetail();if(more)document.querySelector('#caseDetail [data-more]').open=true;}
if(b.dataset.workorder){const c=data.cases.find(c=>c.id===selected);await run('case_action',{id:c.id,revision:c.revision,action:'complete_workorder',workorder_id:b.dataset.workorder,note:$('caseNote').value});renderDetail();}
if(b.dataset.feedback){await run('feedback',{id:selected,verdict:b.dataset.feedback,text:$('correctedExample').value,share:$('shareExample').checked,publish_public:$('publishPublicLesson').checked,public_question:$('publicLessonQuestion').value});renderDetail();}
if(b.dataset.revoke)await run('feedback',{id:b.dataset.revoke,verdict:'REJECTED'});
if(b.hasAttribute('data-save-review-link')){
    const c=data.cases.find(item=>item.id===selected);
    await run('case_action',{id:c.id,revision:c.revision,action:'review_link',review_url:$('caseReviewLink').value});
    renderDetail();
    $('caseSourceEvidence').open=true;
    notice('Individual review link saved.');
}
if(b.dataset.publicPreview){
    let c=data.cases.find(item=>item.id===b.dataset.publicPreview);
    const buttonLabel=b.textContent;
    const adding=b.hasAttribute('data-add-followup');
    const followup=adding?$('publicFollowupText')?.value.trim():'';
    if(adding&&!followup)throw Error('Enter the customer reply first.');
    const sourceUrl=$('publicFollowupLink')?.value.trim()||'';
    b.textContent='Checking details and preparing reply…';
    try{
        if(followup){
            const saved=await run('public_followup',{id:c.id,revision:c.revision,text:followup,source_url:sourceUrl});
            c=data.cases.find(item=>item.id===c.id);
            if($('publicFollowupText'))$('publicFollowupText').value='';
            // The operator explicitly requested an update. Check this reply once without resuming automation.
            renderDetail();
            if(c.automation_paused&&followupNeedsCheck(c)&&saved.revision===c.revision){
                await run('analyse',{id:c.id});
                renderDetail();
            }
            notice('Customer reply saved. Nothing was posted.');
            return;
        }
        const result=await run('public-preview',{id:c.id,revision:c.revision});
        renderDetail();
        notice(['QUEUED','RUNNING'].includes(result.status)?'Hermes is preparing the reply. This case updates automatically.':'Public reply draft is ready. Review it before sending.');
    }
    finally{b.textContent=buttonLabel;}
}
if(b.dataset.analyse){await run('analyse',{id:b.dataset.analyse});renderDetail(true);}
if(b.dataset.approve)await run('approve_message',{id:b.dataset.approve});if(b.dataset.reject)await run('reject_message',{id:b.dataset.reject});
if(b.dataset.deliver){const r=await run('deliver',{id:b.dataset.deliver});notice('Delivery outcome: '+r.status,r.status!=='DELIVERED');}
if(b.dataset.scan)await run('scan',{id:b.dataset.scan});
if(b.dataset.enableSimple){
    const s=data.sources.find(x=>x.id===b.dataset.enableSimple);
    if(!s||!b.closest('.record-card').querySelector('[data-auto-simple]').checked)throw Error('Select the source and confirm public posting.');
    await run('source',{...sourceTarget(s),auto_reply_simple:true,confirm_auto_reply:true});
}
if(b.dataset.toggleSource){const s=data.sources.find(x=>x.id===b.dataset.toggleSource);await run('source',{...sourceTarget(s),enabled:!s.enabled});}
}catch(err){if($('caseDialog').open&&$('caseError'))$('caseError').textContent=err.message;notice(err.message,true);}});
document.querySelector('.brand').onclick=e=>{e.preventDefault();navigate('overview');};
boot().catch(e=>{$('authGate').hidden=false;$('authError').textContent='Cannot connect to the BeLive server: '+e.message;});
let polling=false;
setInterval(async()=>{
    if(!authState?.user||busy||polling||document.querySelector('input:focus,textarea:focus,select:focus, [data-page="sources"]:not([hidden]) [data-auto-consent]:not([hidden])'))return;
    const dialog=document.querySelector('dialog[open]');
    const current=data.cases.find(c=>c.id===selected);
    if(dialog && (dialog.id!=='caseDialog'||caseEdited||!(assessmentPending(current)||publicDraftPending(current)||autoSendPending(current))))return;
    polling=true;
    try{await refresh(dialog?current:undefined);}
    catch{
        try{await boot();}
        catch(error){notice(error instanceof TypeError?connectionLostMessage:error.message,true);}
    }finally{polling=false;}
},5000);

function chat(messages){return `<div class="conversation">${(messages||[]).map(m=>`<article class="chat-message ${['SUPPORT','AI_SUPPORT'].includes(m.sender)?'support':''}"><small>${esc(m.sender.replaceAll('_',' '))} · ${esc(new Date(m.at).toLocaleString())}</small><p>${esc(m.text)}</p></article>`).join('')||'<p>No published messages yet.</p>'}</div>`;}
function renderAdmin(){
const {provider,model}=data.readiness;
const health=(data.health||[]).find(x=>x.id==='ai'&&x.engine===data.readiness.engine&&x.provider===provider&&x.model===model&&!!x.decisions===!!data.readiness.decisions);$('aiCheckStatus').innerHTML=`<p>Agent engine: <strong>${data.readiness.engine==='hermes'?'Native Hermes Agent':'Direct API — not Hermes'}</strong> · Model: ${esc(data.readiness.model||'No model configured')}</p><p>${health?esc(health.status+' · '+(health.detail||'Checking provider')+' · '+new Date(health.at).toLocaleString()):'No connection check for this exact engine/model has been recorded.'}</p><details><summary>Native Hermes execution evidence</summary>${(data.readiness.native_executions||[]).map(x=>`<p><strong>${esc(x.role)}</strong> · ${esc(x.version)} · ${esc(x.agent_class)} · ${esc(x.api_calls)} model calls<br>Tools used: ${esc((x.executed_tools||[]).join(', ')||'No tools needed')} · ${esc(new Date(x.at).toLocaleString())}</p>`).join('')||'<p>No native Hermes execution has been verified yet.</p>'}</details>`;
$('usersList').innerHTML=(data.users||[]).map(u=>`<p><b>${esc(u.name)}</b> · ${esc(u.id)} · ${esc(u.role)} · ${u.active?'Active':'Inactive'} ${u.active&&u.id!==data.operator.id?`<button data-deactivate="${esc(u.id)}">Deactivate account</button>`:''}</p>`).join('');
$('backupsList').innerHTML=(data.backups||[]).map(b=>`<article class="record-card"><b>${esc(new Date(b.at).toLocaleString())}</b> · ${esc(b.bytes)} bytes<p class="source-text">${esc(b.path)}</p><button data-recover="${b.id}">Recover into a separate workspace</button></article>`).join('')||'<p>No verified backups recorded for this database.</p>';
$('recordManagement').innerHTML=(data.records||[]).map(r=>`<article class="record-card"><b>${esc(r.source)}</b> · ${esc(r.id)} · v${r.version||1} · ${r.active===false?'Inactive':r.expires_at&&r.expires_at<new Date().toISOString()?'Expired':'Active'}<p>${esc(r.text)}</p><button data-record="${r.id}">Correct, deactivate or view versions</button></article>`).join('')||'<p>No verified support context recorded.</p>';
}
async function boot(){authState=await request('auth');if(!authState.user)document.querySelectorAll('dialog[open]').forEach(d=>d.close());$('operatorApp').hidden=!authState.user;$('authGate').hidden=!!authState.user;$('authNameLabel').hidden=!authState.setup_required;$('authName').required=authState.setup_required;$('authTitle').textContent=authState.setup_required?'Create the first administrator':'Operator sign-in';$('authIntro').textContent=authState.setup_required?'Choose your own admin credentials for this database. There is no default password.':'Sign in with your staff or administrator account.';$('authSubmit').textContent=authState.setup_required?'Create admin & open dashboard':'Sign in';if(authState.user){await refresh();navigate(location.hash.slice(1)||'overview');openLinkedCase();}}
$('authForm').onsubmit=async e=>{e.preventDefault();$('authSubmit').disabled=true;try{await request(authState.setup_required?'setup':'login',formData(e.target));$('authPassword').value='';await boot();}catch(err){$('authError').textContent=err.message;}finally{$('authSubmit').disabled=false;}};
$('signOut').onclick=()=>request('logout',{}).then(()=>location.reload()).catch(e=>notice(e.message,true));
$('userForm').onsubmit=async e=>{e.preventDefault();try{await run('users',formData(e.target));e.target.reset();}catch(err){notice(err.message,true);}};
$('checkAi').onclick=()=>run('ai-check',{}).then(()=>notice('Real-provider connection check started. Refresh to see its outcome.')).catch(e=>notice(e.message,true));
$('createBackup').onclick=()=>run('backup',{}).then(()=>notice('Verified SQLite backup created.')).catch(e=>notice(e.message,true));
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;try{
if(b.dataset.deactivate)await run('deactivate-user',{id:b.dataset.deactivate});
if(b.dataset.recover){const id=b.dataset.recover;$('utilityContent').innerHTML=`<div class="dialog-heading"><h2>Recover a backup</h2><button data-close="utilityDialog">×</button></div><p>A new database copy will be selected for the next launch. Sources will be paused, pending notifications held and existing access sessions revoked. Support guidance and reusable examples will need fresh review. Review recovered cases before resuming work.</p><label><input id="confirmRecovery" type="checkbox"> I understand that recovery opens a separate workspace after restart</label><button id="recoverNow">Create recovered copy</button><p id="recoveryError" class="error"></p>`;$('utilityDialog').showModal();$('recoverNow').onclick=async()=>{try{await run('restore',{id,confirmed:$('confirmRecovery').checked});$('utilityDialog').close();notice('Recovered copy created for next launch. The current database remains in place.');}catch(err){$('recoveryError').textContent=err.message;}};}
if(b.dataset.record){const r=data.records.find(x=>x.id===b.dataset.record);$('utilityContent').innerHTML=`<div class="dialog-heading"><h2>Support record · v${r.version||1}</h2><button data-close="utilityDialog">×</button></div><label>Source reference<input id="recordSource" value="${esc(r.source)}"></label><label>Verified context<textarea id="recordText">${esc(r.text)}</textarea></label><label>Correction / deactivation reason<textarea id="recordReason"></textarea></label><label>Optional expiry (local time)<input id="recordExpiry" type="datetime-local" value="${localDateTime(r.expires_at)}"></label><label><input id="recordConfirmed" type="checkbox"> I checked the corrected facts against their source</label><button id="correctRecord">Save corrected version</button><button id="deactivateRecord">Deactivate from AI context</button><p id="recordError" class="error"></p><h3>Immutable versions</h3>${(r.history||[]).map(v=>`<p><b>v${v.version||1}</b> · ${esc(v.source)}<br>${esc(v.text)}</p>`).join('')}`;$('utilityDialog').showModal();const save=async action=>{try{await run('record_update',{id:r.id,version:r.version||1,action,source:$('recordSource').value,text:$('recordText').value,reason:$('recordReason').value,confirmed:$('recordConfirmed').checked,expires_at:$('recordExpiry').value?new Date($('recordExpiry').value).toISOString():null});$('utilityDialog').close();}catch(err){$('recordError').textContent=err.message;}};$('correctRecord').onclick=()=>save('CORRECT');$('deactivateRecord').onclick=()=>save('DEACTIVATE');}
}catch(err){notice(err.message,true);}});

function localDateTime(value){if(!value)return '';const d=new Date(value);return new Date(d.getTime()-d.getTimezoneOffset()*60000).toISOString().slice(0,16);}


function renderKnowledge(){
 if($('closureDays')&&document.activeElement!==$('closureDays'))$('closureDays').value=data.closure_policy?.days||7;
 if($('closureStatus'))$('closureStatus').textContent=`Waiting for customer reply: ${data.closure_policy?.days||7} days. No-reply closures do not become learning examples.`;
 const enabled=!!data.automation?.enabled;
 const answers=data.answers||[];
 const active=answers.filter(a=>a.active&&a.verified&&(!a.expires_at||a.expires_at>new Date().toISOString()));
 $('routineSummary').textContent=(enabled?'On: SIMPLE replies are automatic. MODERATE drafts go to staff after AI assessment.':'Off: AI prepares drafts for staff review.')+' '+active.length+' active knowledge entries. '+(data.reports.accepted_answers||0)+' informational answers accepted.';
 $('automationStatus').textContent=enabled?'Routine automation is on. Staff handles exceptions.':'Routine automation is off. Add approved knowledge, then enable it when ready.';
 $('toggleAutomation').textContent=enabled?'Pause routine automation':'Enable routine automation';
 $('knowledgeList').innerHTML=answers.map(a=>`<article class="record-card"><div class="card-heading"><strong>${esc(a.question)}</strong><span>${esc(a.condo_id)} · ${esc(a.language)} · ${a.kind==='GUIDANCE'?'Guidance':'Exact reply'} · v${a.version} · ${a.active&&(!a.expires_at||a.expires_at>new Date().toISOString())?'Active':'Inactive / expired'}</span></div><p class="source-text">${esc(a.answer)}</p><small>${esc(a.source)}</small><div class="case-actions"><button data-edit-answer="${a.id}">Edit knowledge</button>${a.active?`<button data-deactivate-answer="${a.id}">Deactivate</button>`:''}</div></article>`).join('')||'<p>No approved knowledge yet. Add verified company information here. The app does not invent company rules.</p>';
}
$('toggleAutomation').onclick=()=>run('automation_settings',{enabled:!data.automation?.enabled}).then(()=>notice(data.automation.enabled?'Routine automatic replies enabled for new private tenant requests.':'Routine automatic replies paused.')).catch(e=>notice(e.message,true));
$('closureForm').onsubmit=async e=>{e.preventDefault();try{await run('closure_settings',{days:Number($('closureDays').value)});notice('Customer waiting period saved.');}catch(err){notice(err.message,true);}};
$('newKnowledge').onclick=()=>{$('knowledgeForm').reset();$('knowledgeForm').elements.id.value='';$('knowledgeForm').elements.version.value='';};
$('knowledgeForm').onsubmit=async e=>{e.preventDefault();const p=formData(e.target);if(p.version)p.version=Number(p.version);if(!p.id)delete p.id;p.expires_at=p.expires_at?new Date(p.expires_at).toISOString():null;try{await run('answer',p);$('newKnowledge').click();notice('Approved knowledge saved. The AI can use this version for the selected property.');}catch(err){notice(err.message,true);}};
document.addEventListener('click',async e=>{const b=e.target.closest('button');if(!b)return;const id=b.dataset.editAnswer||b.dataset.deactivateAnswer;if(!id)return;const a=data.answers.find(x=>x.id===id);try{if(b.dataset.deactivateAnswer){await run('answer_deactivate',{id:a.id,version:a.version});return;}const f=$('knowledgeForm');for(const key of ['id','version','condo_id','question','category','language','answer','source'])f.elements[key].value=a[key];f.elements.kind.value=a.kind||'EXACT';f.elements.expires_at.value=localDateTime(a.expires_at);f.elements.confirmed.checked=false;f.scrollIntoView({block:'start'});f.elements.question.focus();}catch(err){notice(err.message,true);}});

function agentTrace(c){
 const trace=c.analysis?.agent_trace||data.jobs.find(j=>j.case_id===c.id)?.agent_trace||[];
 return trace.length?'<ol class="agent-trace">'+trace.map(step=>`<li><strong>${esc(step.agent)}</strong><span>${esc(step.status==='COMPLETED'?'Finished':step.status==='FAILED'?'Needs review':'Working')}</span></li>`).join('')+'</ol>':'<p class="muted">The analysis and response agents will appear here after a run. Safety cases may stop before response generation.</p>';
}
window.addEventListener('belive:refresh',()=>refresh().catch(error=>notice(error.message,true)));

window.addEventListener('popstate',()=>navigate(location.hash.slice(1)||'overview'));
$('caseDialog').addEventListener('close',()=>{
    selected=null;
    const url=new URL(location.href);
    if(url.searchParams.has('case')){url.searchParams.delete('case');history.replaceState(null,'',url);}
});
