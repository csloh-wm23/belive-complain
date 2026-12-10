"""Native protocol and staff-routing boundaries, not mocked semantic accuracy.

The messages below are new developer fixtures, absent from the prompt and the
frozen evaluation. Provider answers are controlled to verify that valid choices
are preserved and unsafe/invalid choices cannot bypass the existing workflow.
Real classification accuracy requires a separate native-model evaluation.
"""
import json
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from belive.ai import SupportAI, TOOLS
from belive.service import Service
from belive.settings import Settings


class ClassificationBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.settings=Settings(agent_engine='hermes',llm_provider='openai',llm_model='gpt-6-luna',
                               llm_api_key='fixture-only-not-a-key')
        self.ai=SupportAI(self.settings,self.root/'memory')
        runtime=patch('belive.ai.runtime_python',return_value='fixture-native-executor')
        runtime.start();self.addCleanup(runtime.stop)
        direct=patch('belive.hosted_ai.generate',side_effect=AssertionError('No direct generation fallback'))
        direct.start();self.addCleanup(direct.stop)

    def context(self,text):
        return {'case':{'title':'New fictional boundary scenario','description':text,
                        'category':'OTHER','severity':'UNASSESSED'},
                'tenant_verified':False,'verified_records':[],'conversation':[]}

    def answer(self,text,report_type='COMPLAINT',category='MAINTENANCE',severity='MEDIUM',uncertainty=False):
        return {'report_type':report_type,'relevance':'NON_SUPPORT'if report_type=='NON_SUPPORT'else'SUPPORT',
                'category':category,'severity':severity,'uncertainty':uncertainty,
                'summary':'Controlled provider assessment; no accuracy claim.','evidence':text}

    def native_answer(self,value):return {'text':json.dumps(value)}

    def test_new_multilingual_reports_reach_native_case_tool_without_direct_transport(self):
        reports=[
            'The shared dryer will not start. Which details should I include in my report?',
            '我的电脑突然无法联网，室友的设备正常。我应该先检查什么？',
            'Aircond tidak sejuk sejak semalam. Maklumat apa perlu saya berikan?',
        ]
        for text in reports:
            with self.subTest(text=text),patch('belive.ai.native_request',return_value=self.native_answer(self.answer(text)))as native:
                result=self.ai.analyse(self.context(text),[])
                self.assertEqual(result['evidence'],text)
                self.assertEqual(result['agent_trace'][0]['agent'],'Complaint Analysis Agent')
                native.assert_called_once();call=native.call_args
                self.assertEqual(call.kwargs['role'],'Complaint Analysis Agent')
                self.assertEqual(call.kwargs['tools'],TOOLS)
                self.assertEqual(call.kwargs['dispatch']('read_case_context',{})['context']['case']['description'],text)
                self.assertEqual(json.loads(call.args[0][1]['content'])['case']['description'],text)
                self.assertEqual(call.kwargs['response_schema']['properties']['report_type']['enum'],
                                 ['COMPLAINT','ENQUIRY','NON_SUPPORT'])
                self.assertNotIn(self.settings.llm_api_key,json.dumps(call.args[0]))

    def test_valid_model_message_types_are_not_overwritten_by_question_or_fault_heuristics(self):
        text='The shared dryer sometimes stops early. What should I include when asking about it?'
        for report_type in ('COMPLAINT','ENQUIRY','NON_SUPPORT'):
            category='OTHER'if report_type=='NON_SUPPORT'else'MAINTENANCE'
            value=self.answer(text,report_type,category,'LOW')
            with self.subTest(report_type=report_type),patch('belive.ai.native_request',return_value=self.native_answer(value)):
                result=self.ai.analyse(self.context(text),[])
            self.assertEqual(result['report_type'],report_type)
            self.assertEqual(result['relevance'],value['relevance'])
            self.assertEqual(result['severity'],'LOW')
        # Deliberately supplying different valid predictions for the same message
        # proves absence of local relabelling, not that those predictions are right.

    def test_primary_category_remains_a_model_decision_not_a_keyword_override(self):
        text=('The shared fridge is noisy and cleaning was missed, but my main request is to review '
              'the same electricity charge listed twice on my statement.')
        for category in ('BILLING','MAINTENANCE','CLEANING','OTHER'):
            with self.subTest(category=category),patch('belive.ai.native_request',return_value=self.native_answer(self.answer(text,category=category))):
                result=self.ai.analyse(self.context(text),[])
            self.assertEqual(result['category'],category)
        with patch('belive.ai.native_request',return_value=self.native_answer(self.answer(text,category='MIXED'))):
            with self.assertRaisesRegex(ValueError,'AI_INVALID_VALUES'):
                self.ai.analyse(self.context(text),[])

    def test_native_prediction_routes_by_approved_team_and_uncertainty_still_requires_staff(self):
        with patch('belive.service.load_settings',return_value=self.settings),patch('belive.credentials.apply'):
            service=Service(self.root/'routing.db',self.ai)
        command=lambda name,p:service.command(name,p,secrets.token_hex(16))
        command('routing_settings',{'departments':{'BILLING':'Fixture accounts team','MAINTENANCE':'Fixture repairs team'},'confirmed':True})
        examples=[
            ('Please explain how to query a duplicate charge before I submit a report.','ENQUIRY','BILLING','MEDIUM',False,'Fixture accounts team'),
            ('The shared freezer keeps thawing and my earlier report has no update.','COMPLAINT','MAINTENANCE','MEDIUM',False,'Fixture repairs team'),
            ('I cannot tell whether this new sound means the shared fan is faulty.','COMPLAINT','MAINTENANCE','LOW',True,'Fixture repairs team'),
        ]
        for text,kind,category,severity,uncertainty,team in examples:
            case=command('intake',{'title':'[TEST] Boundary routing fixture','description':text,
                                 'platform':'FACEBOOK','source_id':'BOUNDARY-'+secrets.token_hex(4)})
            value=self.answer(text,kind,category,severity,uncertainty)
            with patch('belive.ai.native_request',return_value=self.native_answer(value)),patch.object(self.ai,'classify_public_guidance')as guidance:
                job=service.analyse(case['id'])
            with service.store.connect()as db:current=service.store.get(db,'case',case['id'])
            self.assertEqual(job['status'],'COMPLETED');self.assertEqual(current['analysis']['report_type'],kind)
            self.assertEqual(current['analysis']['category'],category);self.assertEqual(current['analysis']['uncertainty'],uncertainty)
            self.assertEqual(current['status'],'HUMAN_REVIEW');self.assertEqual(current['staff_destination'],team)
            guidance.assert_not_called()
        with service.store.connect()as db:
            self.assertEqual(service.store.all(db,'public_reply_attempt'),[])
            self.assertFalse(any(m['kind']=='TENANT_RESPONSE'for m in service.store.all(db,'outbox')))

    def test_invalid_assessment_stays_failed_and_immediate_danger_still_bypasses_model(self):
        with patch('belive.service.load_settings',return_value=self.settings),patch('belive.credentials.apply'):
            service=Service(self.root/'safety.db',self.ai)
        text='The shared freezer has failed again. How do I report the problem?'
        case=service.command('intake',{'title':'[TEST] Invalid native fixture','description':text,
            'platform':'FACEBOOK','source_id':'BOUNDARY-INVALID'},secrets.token_hex(16))
        invalid=self.answer(text);invalid['uncertainty']='false'
        with patch('belive.ai.native_request',return_value=self.native_answer(invalid)):
            job=service.analyse(case['id'])
        self.assertEqual(job['status'],'FAILED');self.assertEqual(job['error'],'AI_INVALID_VALUES')
        with service.store.connect()as db:
            saved=service.store.get(db,'case',case['id']);self.assertIsNone(saved['analysis'])
            self.assertEqual(saved['status'],'HUMAN_REVIEW')
        with patch('belive.ai.native_request')as native:
            danger=service.command('intake',{'title':'[TEST] Immediate danger fixture',
                'description':'There is smoke coming from the electrical socket right now.',
                'platform':'FACEBOOK','source_id':'BOUNDARY-DANGER'},secrets.token_hex(16))
        native.assert_not_called();self.assertEqual(danger['severity'],'CRITICAL')
        self.assertEqual(danger['status'],'HUMAN_REVIEW');self.assertTrue(danger['handoff'])


if __name__=='__main__':unittest.main()
