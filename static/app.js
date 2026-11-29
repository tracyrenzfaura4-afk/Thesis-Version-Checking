const form = document.querySelector("#chat-form");
const messageInput = document.querySelector("#message");
const sendButton = document.querySelector("#send-button");
const transcript = document.querySelector("#transcript");
const emptyState = document.querySelector("#empty-state");
const thinkingIndicator = document.querySelector("#thinking");
const errorMessage = document.querySelector("#error-message");
const statusDot = document.querySelector("#status-dot");
const statusText = document.querySelector("#status-text");
const uploadForm = document.querySelector("#upload-form");
const documentFile = document.querySelector("#document-file");
const uploadButton = document.querySelector("#upload-button");
const uploadStatus = document.querySelector("#upload-status");
const documentList = document.querySelector("#document-list");
const analysisCard = document.querySelector("#analysis-card");
const analysisFilename = document.querySelector("#analysis-filename");
const analysisContentMode = document.querySelector("#analysis-content-mode");
const analysisDocumentType = document.querySelector("#analysis-document-type");
const analysisCaseDate = document.querySelector("#analysis-case-date");
const analysisReference = document.querySelector("#analysis-reference");
const analysisOrder = document.querySelector("#analysis-order");
const analysisSummary = document.querySelector("#analysis-summary");
const analysisWarning = document.querySelector("#analysis-warning");
const searchForm = document.querySelector("#search-form");
const searchQuery = document.querySelector("#search-query");
const searchButton = document.querySelector("#search-button");
const searchStatus = document.querySelector("#search-status");
const searchResults = document.querySelector("#search-results");
let selectedAnalysisFilename = "";

async function responseError(response) {
  const result = await response.json().catch(() => ({}));
  return result.detail || "The request could not be completed.";
}

function renderDocuments(documents) {
  documentList.replaceChildren();
  if (documents.length === 0) {
    const empty = document.createElement("li");
    empty.className = "sidebar-status";
    empty.textContent = "No documents indexed yet.";
    documentList.append(empty);
    return;
  }

  for (const documentInfo of documents) {
    const item = document.createElement("li");
    item.className = "document-item";

    const details = document.createElement("div");
    details.className = "document-name";
    const selectButton = document.createElement("button");
    selectButton.type = "button";
    selectButton.className = "document-select";
    selectButton.textContent = documentInfo.filename;
    selectButton.addEventListener("click", () => showAnalysis(documentInfo));
    const count = document.createElement("span");
    count.className = "document-meta";
    count.textContent = `${documentInfo.chunk_count} chunks`;
    details.append(selectButton, count);

    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "delete-button";
    deleteButton.textContent = "Delete";
    deleteButton.addEventListener("click", () => deleteDocument(documentInfo.filename, deleteButton));

    item.append(details, deleteButton);
    documentList.append(item);
  }
}

function showAnalysis(documentInfo) {
  const analysis = documentInfo.analysis || {};
  const contentMode = documentInfo.content_mode || documentInfo.inspection?.content_mode;
  const contentLabels = {
    "text-only": "Text",
    "image-only": "Image",
    "mixed-text-and-image": "Mixed",
  };
  selectedAnalysisFilename = documentInfo.filename || "";
  analysisFilename.textContent = selectedAnalysisFilename;
  analysisContentMode.textContent = contentLabels[contentMode] || "Unknown";
  analysisDocumentType.textContent = analysis.document_type || "Not available";
  analysisCaseDate.textContent = analysis.case_date || "Not available";
  analysisReference.textContent = analysis.case_or_reference_number || "Not available";
  analysisOrder.textContent = analysis.order_or_ruling || "Not available";
  analysisSummary.textContent = analysis.summary || "Not available";

  const warning = documentInfo.warning || documentInfo.inspection?.warning || "";
  analysisWarning.textContent = warning;
  analysisWarning.hidden = !warning;
  analysisCard.hidden = false;
}

async function loadDocuments() {
  try {
    const response = await fetch("/documents");
    if (!response.ok) {
      throw new Error(await responseError(response));
    }
    const result = await response.json();
    renderDocuments(result.documents);
    if (selectedAnalysisFilename) {
      const selected = result.documents.find(
        (documentInfo) => documentInfo.filename === selectedAnalysisFilename,
      );
      if (selected) {
        showAnalysis(selected);
      } else {
        selectedAnalysisFilename = "";
        analysisCard.hidden = true;
      }
    }
  } catch (error) {
    uploadStatus.textContent = error instanceof Error ? error.message : "Could not load documents.";
  }
}

async function deleteDocument(filename, button) {
  button.disabled = true;
  uploadStatus.textContent = `Deleting ${filename}...`;
  try {
    const response = await fetch(`/documents/${encodeURIComponent(filename)}`, { method: "DELETE" });
    if (!response.ok) {
      throw new Error(await responseError(response));
    }
    uploadStatus.textContent = `Deleted ${filename}.`;
    if (selectedAnalysisFilename === filename) {
      selectedAnalysisFilename = "";
      analysisCard.hidden = true;
    }
    await loadDocuments();
  } catch (error) {
    uploadStatus.textContent = error instanceof Error ? error.message : "Could not delete the document.";
    button.disabled = false;
  }
}

function addMessage(role, text) {
  const message = document.createElement("div");
  message.className = `message ${role}`;
  message.textContent = text;
  transcript.append(message);
  transcript.scrollTop = transcript.scrollHeight;
}

async function checkHealth() {
  try {
    const response = await fetch("/health");
    if (!response.ok) {
      throw new Error("Local service is unavailable");
    }

    const health = await response.json();
    const isOnline = health.status === "ok";
    statusDot.classList.toggle("online", isOnline);
    statusDot.classList.toggle("offline", !isOnline);
    statusText.textContent = isOnline ? "Local service online" : "Local service unavailable";
  } catch {
    statusDot.classList.remove("online");
    statusDot.classList.add("offline");
    statusText.textContent = "Local service unavailable";
  }
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = messageInput.value.trim();
  if (!message) {
    messageInput.focus();
    return;
  }

  emptyState.hidden = true;
  errorMessage.hidden = true;
  errorMessage.textContent = "";
  addMessage("user", message);
  messageInput.value = "";
  sendButton.disabled = true;
  thinkingIndicator.hidden = false;

  try {
    const response = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message }),
    });
    const result = await response.json();
    if (!response.ok) {
      throw new Error(result.detail || "The request could not be completed.");
    }

    addMessage("assistant", result.reply);
  } catch (error) {
    errorMessage.textContent = error instanceof Error
      ? error.message
      : "The request could not be completed.";
    errorMessage.hidden = false;
  } finally {
    thinkingIndicator.hidden = true;
    sendButton.disabled = false;
    messageInput.focus();
  }
});

uploadForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const selectedFile = documentFile.files[0];
  if (!selectedFile) {
    uploadStatus.textContent = "Choose a PDF or DOCX file first.";
    return;
  }

  uploadButton.disabled = true;
  uploadStatus.textContent = (
    "Uploading and indexing. Scanned/image pages can take longer to read..."
  );
  const body = new FormData();
  body.append("file", selectedFile);
  try {
    const response = await fetch("/documents/upload", { method: "POST", body });
    if (!response.ok) {
      throw new Error(await responseError(response));
    }
    const result = await response.json();
    uploadStatus.textContent = `Indexed ${result.filename} (${result.chunk_count} chunks).`;
    showAnalysis({
      filename: result.filename,
      content_mode: result.inspection.content_mode,
      warning: result.inspection.warning,
      analysis: result.analysis,
    });
    documentFile.value = "";
    await loadDocuments();
  } catch (error) {
    uploadStatus.textContent = error instanceof Error ? error.message : "Could not upload the document.";
  } finally {
    uploadButton.disabled = false;
  }
});

searchForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const query = searchQuery.value.trim();
  if (!query) {
    searchQuery.focus();
    return;
  }

  searchButton.disabled = true;
  searchStatus.textContent = "Searching local documents...";
  searchResults.replaceChildren();
  try {
    const response = await fetch("/documents/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query, top_k: 5 }),
    });
    if (!response.ok) {
      throw new Error(await responseError(response));
    }
    const result = await response.json();
    if (result.results.length === 0) {
      searchStatus.textContent = "No indexed chunks to search.";
      return;
    }

    searchStatus.textContent = `${result.results.length} matching chunks`;
    for (const match of result.results) {
      const item = document.createElement("li");
      item.className = "search-result";
      const heading = document.createElement("p");
      heading.className = "search-result-heading";
      heading.textContent = `${match.filename} · ${match.page_or_section} · similarity ${match.similarity.toFixed(3)}`;
      const snippet = document.createElement("p");
      snippet.className = "search-result-text";
      snippet.textContent = match.text_preview;
      item.append(heading, snippet);
      searchResults.append(item);
    }
  } catch (error) {
    searchStatus.textContent = error instanceof Error ? error.message : "Could not search documents.";
  } finally {
    searchButton.disabled = false;
  }
});

checkHealth();
loadDocuments();
