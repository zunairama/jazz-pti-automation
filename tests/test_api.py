import io
import time
import unittest
from unittest.mock import patch
import fitz
from app import create_app
from services.document_validator import milestone_label

class ApiTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app({'TESTING':True});self.client=self.app.test_client()
    def test_page_and_health(self):
        page=self.client.get('/').text
        self.assertEqual(page.count('name="payment_milestone"'),1)
        self.assertIn('/static/app.js',page);self.assertIn('/static/style.css',page)
        self.assertEqual(self.client.get('/api/health').json,{'success':True,'data':{'status':'ok'}})
    def test_no_documents_is_json_error(self):
        r=self.client.post('/api/pti/generate',data={})
        self.assertEqual(r.status_code,400);self.assertEqual(r.json['error']['code'],'VALIDATION_ERROR')
    def test_inspect_contract(self):
        expected={'invoices':[],'rings':[],'unmatched':[],'documents':[]}
        with patch('routes.pti_routes.save_documents',return_value=[]),patch('routes.pti_routes.inspect_documents',return_value=expected):
            r=self.client.post('/api/pti/inspect',data={'documents':(io.BytesIO(b'test'),'test.pdf')})
        self.assertEqual(r.status_code,200);self.assertTrue(r.json['success']);self.assertEqual(r.json['data'],expected)
    def test_generation_returns_named_pdf_links(self):
        doc=fitz.open();doc.new_page();data=doc.tobytes();doc.close()
        plan={'scenario':'single_invoice_single_ring','invoice_reference':'1184802','po_number':'21285-PMCL','milestone':'004'}
        with patch('routes.pti_routes.save_documents',return_value=[]),patch('routes.pti_routes.prepare_generation',return_value=plan),patch('routes.pti_routes.generate_package',return_value=(data,'PTI Document-1184802.pdf')):
            r=self.client.post('/api/pti/generate',data={'documents':(io.BytesIO(b'test'),'test.pdf')})
        self.assertEqual(r.status_code,201);result=r.json['data'];self.assertEqual(result['payment_milestone'],'004')
        for url,disposition in [(result['preview_url'],'inline'),(result['download_url'],'attachment')]:
            pdf=self.client.get(url);self.assertEqual(pdf.status_code,200);self.assertEqual(pdf.data,data)
            self.assertIn('PTI Document-1184802.pdf',pdf.headers['Content-Disposition']);self.assertTrue(pdf.headers['Content-Disposition'].startswith(disposition))
        self.assertEqual(self.client.get('/api/pti/'+result['id']+'/preview').status_code,302)
    def test_missing_and_expired_pdf(self):
        self.assertEqual(self.client.get('/api/pti/missing/download').status_code,404)
        store=self.app.extensions['pti_previews'];identifier=store.put(b'pdf','test.pdf')
        created,name,data=store.entries[identifier];store.entries[identifier]=(time.monotonic()-store.ttl-1,name,data)
        r=self.client.get('/api/pti/'+identifier+'/download');self.assertEqual(r.status_code,410);self.assertEqual(r.json['error']['code'],'PDF_EXPIRED')
    def test_all_milestone_cycles_and_invalid_values(self):
        for raw,expected in [('1','001'),('004','004'),('5','005'),('12','012'),('1000','1000')]:self.assertEqual(milestone_label(raw),expected)
        for value in ('','0','000','-1','1.5','abc'):
            with self.assertRaises(ValueError):milestone_label(value)
    def test_malformed_attachment_selection(self):
        with patch('routes.pti_routes.save_documents',return_value=[]):
            r=self.client.post('/api/pti/generate',data={'documents':(io.BytesIO(b'test'),'test.pdf'),'attachment_keys':'not JSON'})
        self.assertEqual(r.status_code,400)
    def test_upload_limit_and_unknown_route(self):
        self.app.config['MAX_CONTENT_LENGTH']=20
        r=self.client.post('/api/pti/inspect',data={'documents':(io.BytesIO(b'x'*100),'test.pdf')})
        self.assertEqual(r.status_code,413);self.assertEqual(r.json['error']['code'],'UPLOAD_TOO_LARGE')
        self.assertEqual(self.client.get('/not-found').json['success'],False)
if __name__=='__main__':unittest.main()
