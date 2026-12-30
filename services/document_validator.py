"""Validate document sets and prepare a generation plan without drawing PDFs."""
import re
from decimal import Decimal
import fitz
from .document_parser import (read, field, ring_keys, invoice_info, invoice_identity,
    invoice_ring_rows, invoice_reference, ring_code, supporting_ring_keys,
    single_invoice_fields, number_value)

def check_summary(path,records,po):
    with fitz.open(path) as summary_doc:
        text='\n'.join(p.get_text(sort=True) for p in summary_doc)
    summary_po=field(r'PO\s*#\s*(\d+)',text,'Commercial summary PO')
    if summary_po!=po.split('-')[0]:raise ValueError('Commercial summary PO does not match the purchase order.')
    entries=re.findall(r'\b(\d{6,})\s+(\d{1,2}-[A-Za-z]{3}-\d{2,4})\s+([\d,]+(?:\.\d+)?)\s+\d+(?:\.\d+)?%',text)
    # Use spatially sorted text for summaries whose PDF storage order differs.
    if not entries:
        with fitz.open(path) as doc:
            text='\n'.join(p.get_text(sort=True) for p in doc)
        entries=re.findall(r'\b(\d{6,})\s+(\d{1,2}-[A-Za-z]{3}-\d{2,4})\s+([\d,]+(?:\.\d+)?)\s+\d+(?:\.\d+)?%',text)
    if len(entries)!=len(records) or len({e[0] for e in entries})!=len(entries):
        raise ValueError('Commercial summary invoice rows could not be matched. Upload the complete individual invoices and summary.')
    expected={r['number']:r for r in records}
    for number,date,value in entries:
        if number not in expected or number_value(value)!=expected[number]['amount']:
            raise ValueError('Commercial summary invoice amounts do not match the individual invoices.')
        if date.lower() not in {expected[number]['date'].strftime(f).lower() for f in ('%d-%b-%y','%d-%b-%Y')}:
            raise ValueError('Commercial summary invoice dates do not match the individual invoices.')
    total=number_value(field(r'Invoice Amount\s+([\d,.]+)',text,'Commercial summary before-tax total'))
    if total!=sum((r['amount'] for r in records),Decimal(0)):
        raise ValueError('Commercial summary total does not match the invoice before-tax total.')

def match_supporting(records,acceptances,selection):
    """An unmatched filename needs explicit user confirmation; no fuzzy aliases."""
    matches=[];used=set();selected={}
    available={ring_code(r['key']) for r in records}
    for i,a in enumerate(acceptances):
        choice=selection.get('attachment_key_'+str(a[3]),'')
        if choice:
            if choice not in available:raise ValueError('Invalid supporting-document Ring ID selection.')
            selected[i]=choice
    for record in records:
        key=record['key'];code=ring_code(key)
        candidates=[]
        for i,a in enumerate(acceptances):
            keys=supporting_ring_keys(a[0],a[1],a[2])
            if (i in selected and selected[i]==code) or (i not in selected and key in keys):candidates.append((i,a))
        if len(candidates)!=1:raise ValueError(f"Select or confirm exactly one ATP/PAC document for {key[0]} Ring {key[1]}.")
        i,a=candidates[0]
        if i in used and (i in selected or key not in ring_keys(a[2])):
            raise ValueError('A reused ATP/PAC must explicitly identify each billed Ring ID in its text.')
        used.add(i);matches.append(a[0])
    if len(used)!=len(acceptances):raise ValueError('Some ATP/PAC documents have no matching billed Ring ID.')
    return matches

def milestone_label(code):
    value=str(code).strip()
    if not re.fullmatch(r'[0-9]+',value) or not value.strip('0'):
        raise ValueError('Enter a positive whole number for Payment Milestone, for example 1, 4 or 5.')
    # A minimum of three digits; later cycles remain available (004, 005, ...).
    return value.lstrip('0').zfill(3)

def inspect_documents(documents):
    invoices=[{'index':d['index'],'number':field(r'Invoice Number\s+(\S+)',d['text'],'Invoice number'),'filename':d['filename']} for d in documents if d['role']=='invoice']
    paths=[d['path'] for d in documents if d['role']=='invoice']
    acceptances=[d for d in documents if d['role']=='acceptance']
    rings=[];unmatched=[]
    if len(paths)==1 and (len(acceptances)>1 or len(ring_keys(read(paths[0])))>1):
        records=invoice_ring_rows(paths[0]);keys={r['key'] for r in records}
        rings=[{'code':ring_code(r['key']),'label':f"{r['key'][0]} Ring {r['key'][1]}"} for r in records]
        for d in acceptances:
            matches=keys.intersection(supporting_ring_keys(d['path'],d['filename'],d['text']))
            if not matches:unmatched.append({'index':d['index'],'filename':d['filename']})
    if not invoices:raise ValueError('No individual invoice was found in the selected files.')
    return {'invoices':invoices,'rings':rings,'unmatched':unmatched,
            'documents':[{'index':d['index'],'filename':d['filename'],'role':d['role']} for d in documents]}


def prepare_generation(documents,department,location,payment_milestone,attachment_keys=None):
    department=department.strip();location=location.strip()
    if not department or not location:raise ValueError('Department and location are required.')
    if len(department)>60 or len(location)>60:raise ValueError('Department and location must not exceed 60 characters.')
    code=milestone_label(payment_milestone)
    invoices=[d['path'] for d in documents if d['role']=='invoice']
    orders=[d['path'] for d in documents if d['role']=='po']
    summaries=[d['path'] for d in documents if d['role']=='summary']
    acceptances=[(d['path'],d['filename'],d['text'],d['index']) for d in documents if d['role']=='acceptance']
    if len(orders)!=1 or not invoices or not acceptances or len(summaries)>1:
        raise ValueError('Select one PO, the individual invoice(s), matching ATP/PAC documents and at most one commercial summary.')
    po=field(r'PO No\s*:\s*([\w-]+)',read(orders[0]),'PO number').upper()
    identities=[invoice_identity(path) for path in invoices]
    if len({r['number'] for r in identities})!=len(identities):raise ValueError('Duplicate invoice number detected.')
    if any(r['po']!=po for r in identities):raise ValueError('Invoice PO does not match the uploaded purchase order.')
    total=sum((r['amount'] for r in identities),Decimal(0))
    po_total=number_value(field(r'Total Value\s*:?\s*([\d,]+(?:\.\d+)?)',read(orders[0]),'PO before-tax value'))
    if total>po_total:raise ValueError('Invoice total exceeds the purchase order before-tax value.')
    if len({r['date'] for r in identities})!=1:raise ValueError('These invoices have different dates. Generate separate PTIs for each invoice date.')
    plan={'po':orders[0],'po_number':po,'department':department,'location':location,'milestone':code}
    if len(invoices)==1 and (len(acceptances)>1 or len(ring_keys(read(invoices[0])))>1):
        records=invoice_ring_rows(invoices[0])
        for record in records:record['milestone']=code
        selection={'attachment_key_'+str(index):value for index,value in (attachment_keys or {}).items()}
        matched=match_supporting(records,acceptances,selection)
        if summaries:raise ValueError('This single-invoice package does not require a combined commercial summary.')
        return {**plan,'scenario':'single_invoice_multiple_rings','records':records,'sources':invoices+orders+matched,'invoice_reference':records[0]['number']}
    if len(invoices)==1 and len(acceptances)==1 and not summaries and re.search(r'IRU Charges\s+for\s*-',read(invoices[0]),re.I):
        single_invoice_fields(invoices[0],orders[0],department,location)
        return {**plan,'scenario':'single_invoice_single_ring','invoice':invoices[0],'acceptance':acceptances[0][0],'invoice_reference':identities[0]['number']}
    records=[invoice_info(p) for p in invoices]
    for record in records:record['milestone']=code
    records.sort(key=lambda r:(int(r['number']) if r['number'].isdigit() else 0,r['number']))
    if len({r['key'] for r in records})!=len(records):raise ValueError('More than one invoice refers to the same Ring ID. Review the invoice grouping first.')
    selection={'attachment_key_'+str(index):value for index,value in (attachment_keys or {}).items()}
    matched=match_supporting(records,acceptances,selection)
    names={d['path']:d['filename'] for d in documents}
    for record,path in zip(records,matched):
        city=re.split(r'\s*[-–]\s*'+re.escape(record['key'][0]),names[path],flags=re.I)[0].strip()
        if city==names[path] or not city:raise ValueError('City could not be identified from ATP/PAC filename: '+names[path])
        record['city']=city
    if summaries:check_summary(summaries[0],records,po)
    return {**plan,'scenario':'multiple_invoices_multiple_rings','records':records,
            'sources':summaries+[r['path'] for r in records]+orders+matched,'invoice_reference':invoice_reference(records)}
