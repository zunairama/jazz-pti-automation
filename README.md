# Jazz PTI - corrected layout and fixed signature

Windows / VS Code terminal, inside this extracted folder:

```
py -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python app.py
```

Open http://127.0.0.1:8088. Select all three source PDFs in the one upload control. Click Generate PTI PDF. Stop with Ctrl+C before changing versions.

Changes: original template backdrop preserves borders, logo and static text. Confirmed contractor signature/name are fixed on the generated PTI first page only. Invoice date fills the date box. Deduction input is removed and its PDF cell remains blank; net equals invoice before-tax amount. Source pages are appended unchanged in Invoice / PO / ATP-PAC order.

Scope: supplied single-invoice/single-PO text PDF format and Off-net service description. Scanned ATP/PAC classification uses its filename; automatic acceptance verification/OCR is not implemented. Other scenarios require examples and testing. Fixed artwork backdrop is high resolution; variable values remain searchable text. This is a localhost pilot, not a production deployment certification.

Preview update: Generate displays the PDF below the form. Download occurs only when Download PDF is clicked. The preview is held in your browser tab and is cleared on refresh/close.
