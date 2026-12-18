'use strict';
const form = document.getElementById('upload-form');
const status = document.getElementById('generation-status');
const button = document.getElementById('generate-button');
const resultSection = document.getElementById('pdf-result');
const mappings = document.getElementById('milestones');
let inspecting = false;
let inspectionVersion = 0;
let inspectionController = null;

async function apiResult(response) {
  const result = await response.json();
  if (!response.ok || !result.success) {
    throw new Error(result.error?.message || 'The request could not be completed.');
  }
  return result.data;
}

form.elements.documents.addEventListener('change', async () => {
  const version = ++inspectionVersion;
  if (inspectionController) inspectionController.abort();
  inspectionController = new AbortController();
  mappings.replaceChildren();
  resultSection.hidden = true;
  inspecting = true;
  button.disabled = true;
  status.textContent = 'Reading your documents...';
  try {
    const response = await fetch('/api/pti/inspect', {
      method: 'POST', body: new FormData(form), signal: inspectionController.signal
    });
    const data = await apiResult(response);
    if (version !== inspectionVersion) return;
    for (const attachment of data.unmatched || []) {
      const label = document.createElement('label');
      label.textContent = 'Confirm Ring ID for: ' + attachment.filename;
      const select = document.createElement('select');
      select.dataset.attachmentIndex = String(attachment.index);
      select.required = true;
      const empty = new Option('Select after confirming the document reference', '');
      select.append(empty);
      for (const ring of data.rings) select.append(new Option(ring.label, ring.code));
      label.append(document.createElement('br'), select);
      mappings.append(label);
    }
    status.textContent = 'Documents are ready. Enter the Payment Milestone, then generate the PTI.';
  } catch (error) {
    if (error.name !== 'AbortError' && version === inspectionVersion) status.textContent = error.message;
  } finally {
    if (version === inspectionVersion) { inspecting = false; button.disabled = false; }
  }
});

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  if (inspecting) return;
  button.disabled = true;
  resultSection.hidden = true;
  status.textContent = 'Generating your PDF...';
  const body = new FormData(form);
  const attachmentKeys = {};
  for (const select of mappings.querySelectorAll('select[data-attachment-index]')) {
    attachmentKeys[select.dataset.attachmentIndex] = select.value;
  }
  body.set('attachment_keys', JSON.stringify(attachmentKeys));
  try {
    const data = await apiResult(await fetch('/api/pti/generate', {method: 'POST', body}));
    const download = document.getElementById('download-pdf');
    download.href = data.download_url;
    download.download = data.filename;
    document.getElementById('open-pdf').href = data.preview_url;
    document.getElementById('pdf-preview').src = data.preview_url;
    resultSection.hidden = false;
    status.textContent = 'PDF generated. Preview it below, then click Download PDF if needed.';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    button.disabled = false;
  }
});
