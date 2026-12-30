"""Read invoice/PO fields and service-table rows from uploaded PDFs."""
import hashlib
import json
import re
from datetime import datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
import fitz

ASSET_ROOT=Path(__file__).resolve().parents[1]/'assets'

def read(path):
    with fitz.open(path) as d:
        if d.is_encrypted: raise ValueError('Password-protected PDFs are not supported.')
        return '\n'.join(p.get_text() for p in d)

def field(pattern,text,label):
    m=re.search(pattern,text,re.I|re.S)
    if not m: raise ValueError(f'{label} could not be read. Check the PDF format; scanned files may require OCR.')
    return re.sub(r'\s+',' ',m.group(1)).strip()

def money(value):
    return f'{value:,.0f}' if value == value.to_integral_value() else f'{value:,.2f}'

def ring_keys(text):
    keys=set()
    pattern=r'\b((?:[A-Z]{3,6}\d{3,}\s*(?:&|/|and)\s*)*[A-Z]{3,6}\d{3,})\s*[- ]*Ring\s*[- ]*(\d+)\b'
    for m in re.finditer(pattern,text,re.I):
        for site in re.findall(r'[A-Z]{3,6}\d{3,}',m.group(1),re.I):keys.add((site.upper(),int(m.group(2))))
    return keys

def number_value(value):
    result=Decimal(value.replace(',',''))
    if not result.is_finite() or result < 0:
        raise ValueError('Invalid document amount.')
    return result

def invoice_info(path):
    text=read(path)
    number=field(r'Invoice Number\s+(\S+)',text,'Invoice number')
    po=field(r'PO\s*#\s*([\w-]+)',text,'Invoice PO number').upper()
    amount=number_value(field(r'Bill Before Tax\s+([\d,.]+)',text,'Invoice before-tax amount'))
    date=field(r'Bill Date\s+(\S+)',text,'Invoice date')
    parsed=None
    for fmt in ('%d-%b-%Y','%d-%b-%y'):
        try: parsed=datetime.strptime(date,fmt);break
        except ValueError: pass
    if parsed is None: raise ValueError('Invoice date could not be read: '+date)
    # Read the Description column itself; page-wide reading interleaves adjacent columns.
    descriptions=[]
    with fitz.open(path) as doc:
        for page in doc:
            headers=page.search_for('Description')
            periods=page.search_for('Bill Period')
            for h in headers:
                right=[r.x0 for r in periods if r.x0>h.x0 and abs(r.y0-h.y0)<40]
                if right:
                    clip=fitz.Rect(h.x0-3,h.y1,min(right)-2,page.rect.height-95)
                    descriptions.append(page.get_text(clip=clip,sort=True))
    description=' '.join(descriptions) or text
    keys=ring_keys(description)
    if len(keys)!=1:
        raise ValueError(f'Invoice {number}: one identifiable Ring ID is required. Check the service description.')
    key=next(iter(keys))
    normalized=re.sub(r'\s+',' ',description)
    length=field(r'\bPO\s*-?\s*([\d.]+)\s*km',normalized,'PO ring length for invoice '+number)
    return dict(path=path,number=number,po=po,amount=amount,date=parsed,key=key,length=length)

def invoice_reference(records):
    ids=list(dict.fromkeys(r['number'] for r in records))
    if len(ids)==1:return ids[0]
    first,last=ids[0],ids[-1]
    if all(i.isdigit() and len(i)==len(first) for i in ids):
        prefix=0
        for a,b in zip(first,last):
            if a!=b:break
            prefix+=1
        # Retain at least the last two digits, as on the supplied PTI reference.
        prefix=min(prefix,len(last)-2)
        return first+'-'+last[prefix:]
    return ', '.join(ids)

def invoice_identity(path):
    text=read(path)
    date=field(r'Bill Date\s+(\S+)',text,'Invoice date')
    parsed=None
    for fmt in ('%d-%b-%Y','%d-%b-%y'):
        try:parsed=datetime.strptime(date,fmt);break
        except ValueError:pass
    if parsed is None:raise ValueError('Invoice date could not be read: '+date)
    return {'path':path,'number':field(r'Invoice Number\s+(\S+)',text,'Invoice number'),
            'po':field(r'PO\s*#\s*([\w-]+)',text,'Invoice PO number').upper(),
            'date':parsed,'amount':number_value(field(r'Bill Before Tax\s+([\d,.]+)',text,'Invoice before-tax amount'))}

def invoice_ring_rows(path):
    """Read service rows by PDF column coordinates, not page-wide text order."""
    identity=invoice_identity(path);rows=[]
    with fitz.open(path) as doc:
        for page in doc:
            words=page.get_text('words')
            for h in page.search_for('Description'):
                periods=[r for r in page.search_for('Bill Period') if r.x0>h.x0 and abs(r.y0-h.y0)<25]
                otc=[r for r in page.search_for('OTC') if r.x0>h.x1 and abs(r.y0-h.y0)<10]
                recurring=[r for r in page.search_for('Recurring') if r.x0>h.x1 and abs(r.y0-h.y0)<10]
                sr=[r for r in page.search_for('Sr.') if r.x0<h.x0 and abs(r.y0-h.y0)<10]
                if not(periods and otc and recurring and sr):continue
                anchors=sorted([w for w in words if sr[0].x0-8<=w[0]<=sr[0].x1+2 and w[1]>h.y1+2 and w[1]<page.rect.height-90 and re.fullmatch(r'\d{1,3}',w[4])],key=lambda w:w[1])
                for i,anchor in enumerate(anchors):
                    y0=anchor[1]-1;y1=anchors[i+1][1]-1 if i+1<len(anchors) else page.rect.height-95
                    desc=re.sub(r'\s+',' ',page.get_text(clip=fitz.Rect(h.x0-3,y0,periods[0].x0-2,y1),sort=True)).strip()
                    keys=ring_keys(desc)
                    if len(keys)!=1:raise ValueError(f"Invoice {identity['number']} service row {anchor[4]}: Ring ID could not be read uniquely.")
                    key=next(iter(keys))
                    amounts=[w[4] for w in words if otc[0].x0-25<=w[0]<recurring[0].x0-3 and abs(w[1]-anchor[1])<3 and re.fullmatch(r'[\d,]+\.\d{2}',w[4])]
                    if len(amounts)!=1:raise ValueError('Cannot read the before-tax OTC amount for '+key[0])
                    length=field(r'Ring\s*0*\d+\s*-\s*(?:(?:On|Off)\s*-?\s*Net\s*:\s*)?([\d.]+)\s*km',desc,'Ring length for '+key[0])
                    city=field(r'IRU Charges\s+for\s*-\s*1 Pair\s*-\s*(.*?)\s*-\s*[A-Z]{3,6}\d+',desc,'City for '+key[0])
                    row=dict(identity);row.update(key=key,length=length,city=city,description=desc,amount=number_value(amounts[0]),line_order=int(anchor[4]))
                    rows.append(row)
    if not rows:raise ValueError('No readable ring-wise invoice service rows were found.')
    rows.sort(key=lambda r:r['line_order'])
    if len({r['line_order'] for r in rows})!=len(rows):raise ValueError('Repeated invoice service row numbers were found.')
    if [r['line_order'] for r in rows]!=list(range(1,len(rows)+1)):raise ValueError('Invoice service rows are incomplete.')
    if len({r['key'] for r in rows})!=len(rows):raise ValueError('Repeated Ring IDs in invoice service rows require review.')
    if sum((r['amount'] for r in rows),Decimal(0))!=identity['amount']:
        raise ValueError('Ring-wise before-tax amounts do not add up to the invoice Bill Before Tax. No PTI was generated.')
    return rows

def ring_code(key):return f'{key[0]}:{key[1]}'

def pti_filename(invoice_number):
    reference=re.sub(r'[^A-Za-z0-9_-]','_',str(invoice_number))
    return 'PTI Document-'+reference+'.pdf'

@lru_cache(maxsize=1)
def reviewed_references():
    data=json.loads((ASSET_ROOT/'reviewed_supporting_references.json').read_text(encoding='utf-8'))
    return {item['sha256']:{(r['site'],r['ring']) for r in item['rings']} for item in data['references']}


def supporting_ring_keys(path,name,text):
    digest=hashlib.sha256(Path(path).read_bytes()).hexdigest()
    reviewed=reviewed_references().get(digest)
    if reviewed is not None:return set(reviewed)
    return ring_keys(name) or ring_keys(text)


def save_documents(uploads,directory):
    """Save files under generated names; retain the client name only as metadata."""
    documents=[];seen=set()
    for index,upload in enumerate(uploads):
        name=upload.filename or ''
        if not name.lower().endswith('.pdf'):raise ValueError('All files must be PDFs.')
        path=Path(directory)/f'document_{index}.pdf';upload.save(path)
        digest=hashlib.sha256(path.read_bytes()).hexdigest()
        if digest in seen:raise ValueError('Duplicate PDF selected: '+name)
        seen.add(digest)
        text=read(path)
        if re.search(r'Permission to Invoice',text,re.I):raise ValueError('Ready PTI detected. Select source documents only, without the sample PTI.')
        if re.search(r'Invoice Number',text,re.I) and re.search(r'Bill Before Tax',text,re.I):role='invoice'
        elif re.search(r'PURCHASE ORDER',text,re.I) and re.search(r'PO No',text,re.I):role='po'
        elif re.search(r'Commercial Invoice',text,re.I) and re.search(r'Sales Tax Inv',text,re.I):role='summary'
        elif re.search(r'Acceptance Certificate|ATP Document',text,re.I) or re.search(r'ATP|PAC|acceptance',name,re.I):role='acceptance'
        else:raise ValueError('Cannot identify document: '+name)
        documents.append({'index':index,'filename':name,'path':path,'text':text,'role':role})
    return documents


def single_invoice_fields(invoice,po,department,location):
    inv,order=read(invoice),read(po)
    pn=field(r'PO No\s*:\s*([\w-]+)',order,'PO number')
    ip=field(r'PO\s*#\s*([\w-]+)',inv,'Invoice PO number')
    if pn!=ip: raise ValueError(f'PO mismatch: invoice {ip}, purchase order {pn}.')
    number=field(r'Invoice Number\s+(\S+)',inv,'Invoice number')
    amount=Decimal(field(r'Bill Before Tax\s+([\d,.]+)',inv,'Invoice before-tax amount').replace(',',''))
    total=Decimal(field(r'Total Value\s*:?\s*([\d,]+(?:\.\d+)?)',order,'PO tax-exclusive total').replace(',',''))
    deduct=Decimal('0')
    if not all(v.is_finite() for v in [amount,total,deduct]) or not 0<=deduct<=amount: raise ValueError('Invalid deduction or amount.')
    contractor=field(r'Order To\s*:\s*([^\n]+)',order,'Contractor')
    project=field(r'Notes / Special Instructions \(if any\):\s*([^\n]+)',order,'PO project description')
    service=field(r'(IRU Charges\s+for\s*-.*?(?:Off|On)\s*-?\s*net)',inv,'Invoice service description')
    # Match the original two-line description; omit invoice's generic IRU prefix.
    site=re.sub(r'^IRU Charges\s+for\s*-\s*1\s+Pair\s*-\s*','',service,flags=re.I)
    split=re.search(r'^(.*?)([A-Z]+\d+\s+Ring\s*\d+.*)$',site,re.I)
    description1=project+(split.group(1).strip().rstrip('-').strip() if split else '')+' -'
    description2=split.group(2).strip() if split else site
    date=field(r'Bill Date\s+(\S+)',inv,'Invoice date')
    try:date=datetime.strptime(date,'%d-%b-%Y').strftime('%d-%b-%y')
    except ValueError:raise ValueError('Invoice date format is not supported.')
    money=lambda x:f'{x:,.0f}' if x==x.to_integral_value() else f'{x:,.2f}'
    values={'department':department,'location':location,'contractor':'Wateen Telecom Ltd' if 'WATEEN TELECOM' in contractor.upper() else contractor,
            'po_number':pn,'po_amount':money(total),'invoice_number':number,
            'invoice_amount':money(amount),'invoice_date':date,
            'description1':description1,'description2':description2}
    return values
