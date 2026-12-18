"""HTTP endpoints and temporary generated-PDF storage."""
import io
import json
import secrets
import time
from collections import OrderedDict
from decimal import InvalidOperation
from tempfile import TemporaryDirectory
from threading import Lock
from flask import Blueprint, current_app, jsonify, redirect, render_template, request, send_file, url_for
from werkzeug.exceptions import HTTPException
from services.document_parser import save_documents
from services.document_validator import inspect_documents, prepare_generation
from services.pti_generator import generate_package

bp=Blueprint('pti',__name__)


class PreviewStore:
    """Bounded process-local storage; deliberately not shared between workers."""
    def __init__(self,ttl=3600,max_entries=12,max_bytes=160*1024*1024):
        self.ttl=ttl;self.max_entries=max_entries;self.max_bytes=max_bytes
        self.entries=OrderedDict();self.lock=Lock()

    def put(self,data,filename):
        if len(data)>self.max_bytes:raise ValueError('Generated PDF exceeds the preview storage limit.')
        identifier=secrets.token_urlsafe(24);now=time.monotonic()
        with self.lock:
            for old in list(self.entries):
                if now-self.entries[old][0]>self.ttl:del self.entries[old]
            while self.entries and (len(self.entries)>=self.max_entries or sum(len(v[2]) for v in self.entries.values())+len(data)>self.max_bytes):
                self.entries.popitem(last=False)
            self.entries[identifier]=(now,filename,data)
        return identifier

    def get(self,identifier):
        with self.lock:
            item=self.entries.get(identifier)
            if item is None:return None,404
            if time.monotonic()-item[0]>self.ttl:
                del self.entries[identifier];return None,410
            return item,200


def failure(code,message,status):
    return jsonify(success=False,error={'code':code,'message':message}),status


def store():return current_app.extensions['pti_previews']


def uploads():
    files=request.files.getlist('documents')
    if not files or any(not f.filename for f in files):raise ValueError('Select the source PDFs together using the documents field.')
    return files


def attachment_selection():
    raw=request.form.get('attachment_keys','{}')
    try:values=json.loads(raw)
    except (TypeError,ValueError):raise ValueError('attachment_keys must be a JSON object.')
    if not isinstance(values,dict) or any(not str(k).isdigit() or not isinstance(v,str) for k,v in values.items()):
        raise ValueError('attachment_keys must map upload indexes to Ring ID strings.')
    return values


@bp.get('/')
def index():return render_template('index.html',error=None)


@bp.post('/api/pti/inspect')
def inspect():
    with TemporaryDirectory() as tmp:
        documents=save_documents(uploads(),tmp)
        data=inspect_documents(documents)
    return jsonify(success=True,data=data)


@bp.post('/api/pti/generate')
def generate():
    with TemporaryDirectory() as tmp:
        documents=save_documents(uploads(),tmp)
        plan=prepare_generation(documents,request.form.get('department',''),request.form.get('location',''),
                                request.form.get('payment_milestone',''),attachment_selection())
        data,filename=generate_package(plan)
    identifier=store().put(data,filename)
    return jsonify(success=True,data={
        'id':identifier,'filename':filename,'scenario':plan['scenario'],
        'invoice_reference':plan['invoice_reference'],'po_number':plan['po_number'],
        'payment_milestone':plan['milestone'],
        'preview_url':url_for('pti.preview_named',identifier=identifier,filename=filename),
        'download_url':url_for('pti.download',identifier=identifier),
        'expires_in_seconds':store().ttl}),201


def retrieve(identifier):
    item,status=store().get(identifier)
    if item is None:
        return None,failure('PDF_EXPIRED' if status==410 else 'PDF_NOT_FOUND',
                            'Generate the PTI again to view or download this PDF.',status)
    return item,None


@bp.get('/api/pti/<identifier>/preview')
def preview(identifier):
    item,error=retrieve(identifier)
    if error is not None:return error
    return redirect(url_for('pti.preview_named',identifier=identifier,filename=item[1]),code=302)


@bp.get('/api/pti/<identifier>/preview/<filename>')
def preview_named(identifier,filename):
    item,error=retrieve(identifier)
    if error is not None:return error
    if filename!=item[1]:return failure('PDF_NOT_FOUND','PDF filename does not match.',404)
    return pdf_response(item,False)


@bp.get('/api/pti/<identifier>/download')
def download(identifier):
    item,error=retrieve(identifier)
    if error is not None:return error
    return pdf_response(item,True)


def pdf_response(item,attachment):
    _,filename,data=item
    response=send_file(io.BytesIO(data),mimetype='application/pdf',as_attachment=attachment,download_name=filename)
    response.headers['Cache-Control']='private, no-store'
    return response


@bp.get('/api/health')
def health():return jsonify(success=True,data={'status':'ok'})


def register_routes(app):
    app.extensions['pti_previews']=PreviewStore()
    app.register_blueprint(bp)

    @app.errorhandler(ValueError)
    @app.errorhandler(InvalidOperation)
    @app.errorhandler(RuntimeError)
    def invalid_document(exc):return failure('VALIDATION_ERROR',str(exc),400)

    @app.errorhandler(HTTPException)
    def http_error(exc):
        if exc.code==413:return failure('UPLOAD_TOO_LARGE','Total upload size must not exceed 60 MB.',413)
        return failure('HTTP_ERROR',exc.description,exc.code)

    @app.errorhandler(Exception)
    def unexpected_error(exc):
        current_app.logger.exception('PTI processing failed')
        return failure('INTERNAL_ERROR','The PTI could not be generated. Check the server logs.',500)
