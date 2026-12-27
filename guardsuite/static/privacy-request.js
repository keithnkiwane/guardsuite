const form = document.getElementById("privacy-request-form");
const errorBox = document.getElementById("privacy-error");
const okBox = document.getElementById("privacy-ok");

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  okBox.textContent = "";
  try {
    const response = await fetch("/api/privacy/requests", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        email: form.email.value,
        request_type: form.request_type.value,
        details: form.details.value,
      }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok) throw new Error(data.error || "Could not save that request.");
    form.reset();
    okBox.textContent = "Your request was saved. GuardSuite will use the email you entered to follow up.";
    okBox.scrollIntoView({ block: "center" });
  } catch (err) {
    errorBox.textContent = err.message || String(err);
    errorBox.scrollIntoView({ block: "center" });
  }
});
