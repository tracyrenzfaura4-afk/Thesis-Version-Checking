const form = document.querySelector("#chat-form");
const messageInput = document.querySelector("#message");
const sendButton = document.querySelector("#send-button");
const transcript = document.querySelector("#transcript");
const emptyState = document.querySelector("#empty-state");
const thinkingIndicator = document.querySelector("#thinking");
const errorMessage = document.querySelector("#error-message");
const statusDot = document.querySelector("#status-dot");
const statusText = document.querySelector("#status-text");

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

checkHealth();
