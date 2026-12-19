const errorBox = document.getElementById("landing-error");

async function post(url, body) {
  const response = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body || {}),
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || "Request failed.");
  return data;
}

function showError(err) {
  errorBox.textContent = err.message || String(err);
}

document.getElementById("sample-btn").addEventListener("click", async () => {
  errorBox.textContent = "";
  const button = document.getElementById("sample-btn");
  button.disabled = true;
  button.textContent = "Opening sample workspace…";
  try {
    await post("/api/sample-workspace");
    location.href = "/app";
  } catch (err) {
    showError(err);
    button.disabled = false;
    button.textContent = "Explore with sample workspace";
  }
});

document.getElementById("login-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  const form = event.target;
  try {
    await post("/api/login", { email: form.email.value, password: form.password.value });
    location.href = "/app";
  } catch (err) {
    showError(err);
  }
});

document.getElementById("signup-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  errorBox.textContent = "";
  const form = event.target;
  try {
    await post("/api/signup", {
      company_name: form.company_name.value,
      email: form.email.value,
      password: form.password.value,
    });
    location.href = "/app";
  } catch (err) {
    showError(err);
  }
});

fetch("/api/session").then((response) => response.json()).then((data) => {
  if (data.signed_in) location.href = "/app";
}).catch(() => {});
