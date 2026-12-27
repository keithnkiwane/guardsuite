const CONSENT_KEY = "guardsuite_consent";

function readConsent() {
  try {
    const raw = localStorage.getItem(CONSENT_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw);
    if (parsed && (parsed.choice === "accepted" || parsed.choice === "rejected")) return parsed;
  } catch (err) {
    return null;
  }
  return null;
}

function writeConsent(choice) {
  const record = { choice, updated_at: new Date().toISOString() };
  try {
    localStorage.setItem(CONSENT_KEY, JSON.stringify(record));
  } catch (err) {
    // Sign-in still works if the browser blocks storage.
  }
  return record;
}

function banner() {
  return document.getElementById("consent-banner");
}

function showBanner() {
  const node = banner();
  if (node) node.hidden = false;
}

function hideBanner() {
  const node = banner();
  if (node) node.hidden = true;
}

function choose(choice) {
  writeConsent(choice);
  hideBanner();
}

function ensureBanner() {
  if (banner()) return;
  const wrap = document.createElement("div");
  wrap.id = "consent-banner";
  wrap.className = "consent-banner";
  wrap.hidden = true;
  wrap.setAttribute("role", "dialog");
  wrap.setAttribute("aria-labelledby", "consent-title");
  wrap.innerHTML = `
    <div class="consent-card">
      <h2 id="consent-title">Cookies and browser storage</h2>
      <p>GuardSuite uses one essential sign-in cookie so a company workspace can stay open. It does not use advertising cookies, analytics cookies, or third-party tracking.</p>
      <p>Accept or Reject saves your choice in this browser. Sign-in still works if you reject. GuardSuite currently has no optional cookies or tracking to turn on.</p>
      <p><a href="/cookies">Read the cookie and browser storage notice</a></p>
      <div class="consent-actions">
        <button type="button" id="consent-accept">Accept</button>
        <button type="button" id="consent-reject">Reject</button>
      </div>
    </div>`;
  document.body.appendChild(wrap);
  document.getElementById("consent-accept").addEventListener("click", () => choose("accepted"));
  document.getElementById("consent-reject").addEventListener("click", () => choose("rejected"));
}

function bindPreferenceButtons() {
  document.querySelectorAll("[data-consent-open]").forEach((button) => {
    button.addEventListener("click", () => showBanner());
  });
}

ensureBanner();
bindPreferenceButtons();
if (!readConsent()) showBanner();
