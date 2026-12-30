"""Render the PTI first page and append source PDFs in the agreed order."""
import json
import re
from decimal import Decimal
from pathlib import Path
import fitz
from .document_parser import (read, field, money, invoice_reference,
    pti_filename, single_invoice_fields, number_value)
from .document_validator import milestone_label

ASSET_ROOT=Path(__file__).resolve().parents[1]/'assets'
def asset(name):return (ASSET_ROOT/name).read_bytes()

def generate(invoice,po,acceptance,department,location,deduction,milestone):
    values=single_invoice_fields(invoice,po,department,location)
    number=values['invoice_number']
    doc=fitz.open(stream=asset('template_fixed.pdf'),filetype='pdf');page=doc[0]
    font=fitz.Font(fontbuffer=asset('bold.ttf'))
    page.insert_font(fontname='PTIBold',fontbuffer=asset('bold.ttf'))
    page.draw_rect((535,161,570,183.4),color=(0,0,0),fill=(.89,.94,.85),width=.65)
    page.draw_line((535,169),(570,169),width=.65)
    page.insert_text((545,164.5), 'Payment',fontname='hebo',fontsize=3.6)
    page.insert_text((544,168), 'Milestone',fontname='hebo',fontsize=3.6)
    page.insert_text((538,179), milestone_label(milestone),fontname='hebo',fontsize=4.2)
    # Recenter the description inside its reduced width.
    for spec in json.loads(asset('fields.json').decode()):
        text=values[spec['key']];size=spec['size'];box=fitz.Rect(spec['bbox'])
        center=440 if spec['key'].startswith('description') else (box.x0+box.x1)/2
        width=font.text_length(text,fontsize=size)
        maxwidth=186 if spec['key'].startswith('description') else (260 if spec['key'] in ['contractor'] else 100 if box.y0<130 else 48)
        while width>maxwidth and size>4:
            size-=.1; width=font.text_length(text,fontsize=size)
        if width>maxwidth:raise ValueError('Text exceeds original field space: '+spec['key'])
        page.insert_text((center-width/2,spec['origin'][1]),text,fontname='PTIBold',fontsize=size)
    for path in [invoice,po,acceptance]:
        with fitz.open(path) as source:doc.insert_pdf(source)
    result=doc.tobytes(garbage=4,deflate=True);doc.close()
    return result,pti_filename(number)

def render_combined(records,po_path,department,location):
    order=read(po_path)
    pn=field(r'PO No\s*:\s*([\w-]+)',order,'PO number').upper()
    po_total=number_value(field(r'Total Value\s*:?\s*([\d,]+(?:\.\d+)?)',order,'PO before-tax value'))
    project=field(r'Notes / Special Instructions \(if any\):\s*([^\n]+)',order,'PO description')
    contractor=field(r'Order To\s*:\s*([^\n]+)',order,'Contractor')
    contractor='Wateen Telecom Ltd' if 'WATEEN TELECOM' in contractor.upper() else contractor
    total=sum((r['amount'] for r in records),Decimal(0))
    if total>po_total:raise ValueError('Invoice total exceeds the purchase order before-tax value.')
    dates={r['date'] for r in records}
    if len(dates)!=1:raise ValueError('These invoices have different dates. Generate separate PTIs for each invoice date.')
    project=re.sub(r'\s*\(Revised PO\).*$', '',project,flags=re.I).strip()
    single_multi=len(records)>1 and len({r['number'] for r in records})==1
    # Original branded header and authorized signature remain unchanged.
    template=fitz.open(stream=asset('template_fixed.pdf'),filetype='pdf')
    doc=fitz.open()
    def put(page,text,box,size=5.28,bold=True,align='center',wrap=False):
        rect=fitz.Rect(box);fontname='hebo' if bold else 'helv';font=fitz.Font(fontname)
        def lines_at(fs):
            lines=[]
            for paragraph in text.split('\n'):
                line=''
                for word in paragraph.split():
                    candidate=(line+' '+word).strip()
                    if line and font.text_length(candidate,fontsize=fs)>rect.width-3:
                        lines.append(line);line=word
                    else:line=candidate
                lines.append(line)
            return lines
        while True:
            lines=lines_at(size) if wrap else [text]
            fits=all(font.text_length(line,fontsize=size)<=rect.width-3 for line in lines)
            if fits and len(lines)*size*1.1<=rect.height:break
            if not wrap and size<=4:wrap=True
            else:
                if size<=3.6:raise ValueError('Text does not fit the PTI field: '+text)
                size=max(3.6,size-.12)
        if size<3.6:raise ValueError('Text does not fit the PTI field: '+text)
        lineheight=size*1.1
        baseline=rect.y0+(rect.height-len(lines)*lineheight)/2+size*.85
        for i,line in enumerate(lines):
            width=font.text_length(line,fontsize=size)
            x=rect.x0+1.5 if align=='left' else rect.x1-1.5-width if align=='right' else rect.x0+(rect.width-width)/2
            page.insert_text((x,baseline+i*lineheight),line,fontname=fontname,fontsize=size)
    # A full first page can contain up to 30 lines without shrinking the signature section.
    for offset in range(0,len(records),30):
        group=records[offset:offset+30]
        page=doc.new_page(width=612,height=792)
        page.insert_font(fontname='hebo')
        page.show_pdf_page(fitz.Rect(0,0,612,154),template,0,clip=fitz.Rect(0,0,612,154))
        for text,box in [(department,(100,99,212,108)),(location,(100,113,212,122)),(pn,(296,99,570,108)),(contractor,(296,113,570,122))]:put(page,text,box)
        edges=[33,50.8,100.8,150.7,211.4,261.4,295.8,345.6,535,570]
        top=154;summary_y=169;summary_end=187 if single_multi else 178;bottom=summary_end+len(group)*9
        page.draw_rect((33,top,570,bottom),color=(0,0,0),fill=(1,1,1),width=.65)
        page.draw_rect((33,top,570,summary_end),color=None,fill=(.89,.94,.85))
        for y in [161,169,summary_end]+[summary_end+i*9 for i in range(1,len(group))]:page.draw_line((33,y),(570,y),width=.65)
        for x in edges[1:-1]:page.draw_line((x,161),(x,bottom),width=.65)
        headers=['Sr No','PO #','PO Amount','Invoice #','Invoice Amount','Deduction','Net Amount','Description Links- Detail','Payment Milestone']
        for i,h in enumerate(headers):put(page,h,(edges[i],161,edges[i+1],169),5.5)
        percent=set(re.findall(r'(?:Off[- ]?Net\s+|Comments:\s*)(\d+%)',' '.join(read(r['path']) for r in records),re.I))
        final_percent=set(re.findall(r'Comments:\s*Final\s+\d+(?:st|nd|rd|th)\s+remaining\s+(\d+%)', ' '.join(read(r['path']) for r in records), re.I))
        if not percent:percent=final_percent
        title=project+('\n'+str(len(records))+'xRings (Listed Below)' if single_multi else ' (Listed Below)')+(' Invoice '+next(iter(percent)) if len(percent)==1 else '')
        vals=['',pn,money(po_total),invoice_reference(records),money(total),'',money(total),title,'']
        for i,v in enumerate(vals):put(page,v,(edges[i],169,edges[i+1],summary_end),5.28 if i<7 else 4.8,wrap=i==7)
        for i,r in enumerate(group):
            y=summary_end+i*9
            # PO length is used here, not the separately stated bill length.
            # City comes from the matched acceptance filename, never from a fixed city default.
            desc=r.get('description') or f"IRU Charges for - 1 Pair - {r['city']} - {r['key'][0]} Ring {r['key'][1]} - {r['length']} km - Off net"
            vals=[str(offset+i+1),'','','' if single_multi else r['number'],money(r['amount']),'',money(r['amount']),desc,milestone_label(r['milestone'])]
            for col,v in enumerate(vals):put(page,v,(edges[col],y,edges[col+1],y+9),4.32,bold=False,align='left' if col==7 else 'right' if col in (4,6) else 'center')
        footer_y=bottom+8
        page.show_pdf_page(fitz.Rect(0,footer_y,612,footer_y+110),template,0,clip=fitz.Rect(0,191,612,301))
        date_y=263.42+footer_y-191
        page.insert_text((346.63,date_y),records[0]['date'].strftime('%d-%b-%y'),fontname='hebo',fontsize=4.32)
    template.close()
    return doc,pn

def generate_package(plan):
    if plan['scenario']=='single_invoice_single_ring':
        return generate(plan['invoice'],plan['po'],plan['acceptance'],plan['department'],plan['location'],'0',plan['milestone'])
    doc,_=render_combined(plan['records'],plan['po'],plan['department'],plan['location'])
    try:
        for path in dict.fromkeys(plan['sources']):
            with fitz.open(path) as source:doc.insert_pdf(source)
        return doc.tobytes(garbage=4,deflate=True),pti_filename(plan['invoice_reference'])
    finally:doc.close()
