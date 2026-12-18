# Jazz PTI Automation

Generate a Permission to Invoice first page and append its supporting documents. Python/Flask handles the API; PyMuPDF reads and assembles PDFs.

## Project structure

```text
app.py                         Application factory and local entry point
routes/
    __init__.py
    pti_routes.py              HTTP endpoints, JSON errors, temporary PDF storage
services/
    __init__.py
    document_parser.py         PDF fields, invoice service rows, document identification
    document_validator.py      PO/amount checks, document matching, scenario selection
    pti_generator.py           PTI drawing and PDF assembly
templates/
    index.html                 Upload/preview page
static/
    style.css
    app.js                     Calls the documented JSON API
assets/
    template_fixed.pdf         Branded backdrop and approved fixed signature/name
    fields.json                Original field positions
    bold.ttf                   Original single-page template font
    reviewed_supporting_references.json
requirements.txt
tests/
    test_api.py                API contract and input checks
README.md
```

The approved logo/signature assets must be retained with the project.

## Windows PowerShell setup

Run inside this project directory:

```powershell
python -m venv .venv
& ".\.venv\Scripts\python.exe" -m pip install -r requirements.txt
& ".\.venv\Scripts\python.exe" app.py
```

Open http://127.0.0.1:8088. Stop with Ctrl+C. If a virtual environment already exists, reuse it.

When replacing the older single-file project, copy these directories and files into the existing project. Keep `.git/`, `.venv/` and your source documents. Stop launching the old `Jazz_PTI_app.py`; start `app.py` instead. This version no longer uses the old POST `/` or `/inspect` endpoints.

## UI workflow

1. Select all source PDFs together; do not upload a ready PTI sample.
2. Enter department, location and **one Payment Milestone** for the entire PTI.
3. Enter cycle 1, 4, 12, etc.; generated codes are 001, 004, 012, etc. The same code applies to all invoice/ring rows.
4. Generate, review the inline preview, and download manually.

Filename: `PTI Document-<invoice reference>.pdf`. No automatic download occurs.

## API handover

Base URL for local development: `http://127.0.0.1:8088`.

| Method | Endpoint | Result |
| --- | --- | --- |
| GET | `/api/health` | JSON health check |
| POST | `/api/pti/inspect` | Identify uploaded source documents and unmatched supporting-document references |
| POST | `/api/pti/generate` | Validate sources, generate PDF and return its URLs |
| GET | `/api/pti/{id}/preview` | Redirect to the PDF's named preview URL |
| GET | `/api/pti/{id}/preview/{filename}` | Inline PDF bytes; use the returned `preview_url` |
| GET | `/api/pti/{id}/download` | PDF download with the correct filename |
| GET | `/` | Local upload page |

### POST /api/pti/inspect

Content type: **multipart/form-data**. Repeat the `documents` field for every source PDF. Include the same files in the same order again when calling generate; upload indexes are zero-based and are scoped to this request. Inspection does not retain uploaded sources.

PowerShell example (replace paths with your files):

```powershell
curl.exe -X POST "http://127.0.0.1:8088/api/pti/inspect" `
  -F "documents=@D:/PTI/invoice.pdf" `
  -F "documents=@D:/PTI/po.pdf" `
  -F "documents=@D:/PTI/acceptance.pdf"
```

200 response:

```json
{
  "success": true,
  "data": {
    "invoices": [{"index": 0, "number": "1182897", "filename": "invoice.pdf"}],
    "rings": [{"code": "MDKA2004:1", "label": "MDKA2004 Ring 1"}],
    "unmatched": [],
    "documents": [
      {"index": 0, "filename": "invoice.pdf", "role": "invoice"},
      {"index": 1, "filename": "po.pdf", "role": "po"},
      {"index": 2, "filename": "acceptance.pdf", "role": "acceptance"}
    ]
  }
}
```

`rings`/`unmatched` are populated for the single-invoice/multiple-rings matching flow; they may be empty in other scenarios. Inspection identifies documents and checks readable ring rows where applicable. Generation always performs the full validation.

### POST /api/pti/generate

Content type: **multipart/form-data**. Do not set the boundary manually when using `FormData`.

| Field | Required | Value |
| --- | --- | --- |
| `documents` | Yes | Repeated PDF file field containing the entire source package |
| `department` | Yes | Text up to 60 characters, e.g. `Rollout` |
| `location` | Yes | Text up to 60 characters, e.g. `South` or `C-B` |
| `payment_milestone` | Yes | Positive whole-number string; `4` becomes `004` |
| `attachment_keys` | No | JSON object mapping an upload index to a confirmed ring code; default `{}` |

Example optional mapping: `{"14":"MDKA2004:1"}`. Use an override only after confirming that the source document belongs to that ring. Exact reviewed supporting PDFs can be matched by the evidence registry automatically.

```powershell
curl.exe -X POST "http://127.0.0.1:8088/api/pti/generate" `
  -F "documents=@D:/PTI/invoice.pdf" `
  -F "documents=@D:/PTI/po.pdf" `
  -F "documents=@D:/PTI/acceptance.pdf" `
  -F "department=Rollout" `
  -F "location=South" `
  -F "payment_milestone=1"
```

201 response:

```json
{
  "success": true,
  "data": {
    "id": "opaque-generated-id",
    "filename": "PTI Document-1182897.pdf",
    "scenario": "single_invoice_multiple_rings",
    "invoice_reference": "1182897",
    "po_number": "24474-PMCL",
    "payment_milestone": "001",
    "preview_url": "/api/pti/opaque-generated-id/preview/PTI%20Document-1182897.pdf",
    "download_url": "/api/pti/opaque-generated-id/download",
    "expires_in_seconds": 3600
  }
}
```

Possible scenario values:

- `single_invoice_single_ring`
- `single_invoice_multiple_rings`
- `multiple_invoices_multiple_rings`

Use `preview_url` as the iframe `src` and `download_url` as the download link. URLs are relative to the API origin. GET preview/download returns `application/pdf`, not JSON, on success. The `Content-Disposition` header is `inline` for preview and `attachment` for download, with the PTI filename. The canonical `/preview` endpoint redirects to the named URL to keep PDF-viewer downloads named correctly.

### JSON errors

```json
{
  "success": false,
  "error": {
    "code": "VALIDATION_ERROR",
    "message": "Invoice PO does not match the uploaded purchase order."
  }
}
```

| HTTP status | Code | Meaning |
| --- | --- | --- |
| 400 | `VALIDATION_ERROR` | Missing/invalid fields, unreadable source, mismatched PO/amount/ring, duplicate or incomplete documents |
| 404 | `PDF_NOT_FOUND` | Unknown/evicted PDF ID or mismatched filename |
| 410 | `PDF_EXPIRED` | The stored preview expired; generate again |
| 413 | `UPLOAD_TOO_LARGE` | Combined upload exceeds 60 MB |
| 404/405 etc. | `HTTP_ERROR` | Unknown endpoint or unsupported HTTP method |
| 500 | `INTERNAL_ERROR` | Unexpected processing failure; details remain in server logs |

## Verification

```powershell
& ".\.venv\Scripts\python.exe" -m unittest discover -s tests -v
```

API contract tests check the JSON response, PDF links/names, required milestone validation, missing inputs and expiry. They do not replace document integration tests.

The supplied Lodhran, Karachi and Multan packages were used separately for integration testing. Their expected page counts are 12, 105 and 31. Client documents are not bundled in this code package.

## Document rules and current boundaries

- One PO per PTI. Readable invoice/PO formats follow the supplied samples; no OCR is implemented for scanned invoice/PO files.
- Invoice numbers, PO numbers, amounts, dates and ring rows are read from sources. Monetary totals use tax-exclusive values.
- The contractor signature/name, logo and PTI backdrop are fixed approved assets. Source PDF pages are appended unchanged.
- Scanned supporting-file matching generally uses filenames. `assets/reviewed_supporting_references.json` also contains one exact reviewed Karachi PDF's SHA-256 fingerprint and its page-7 Acceptance Certificate evidence. It is not a universal MDK/KHI alias rule.
- The original single-ring description retains an LDH-specific split. Different document layouts, city/site prefixes or naming conventions need further testing/generalization.
- Multiple-invoice processing currently requires the same invoice date and distinct Ring IDs. It does not infer milestone years from payment history.
- Use the original source files to retain fingerprint matching; altered/re-saved PDFs may need explicit matching review.

## Storage and deployment

Generated PDFs are held in bounded process-local memory: at most 12 recent items, up to 160 MB, with a one-hour expiry. Restarting clears them, and cache eviction can remove older PDFs earlier. Generate/download URLs are temporary capability links. This is not persistent job storage.

The local application has no authentication and does not configure CORS. Use the same origin for this UI/API. A separate frontend origin or production/multiple-worker deployment needs the appropriate access controls, shared storage and deployment configuration. This package is the modular local backend, not a production deployment.

The assets include an approved signature. Keep the repository private unless the project owner authorizes broader publication.
