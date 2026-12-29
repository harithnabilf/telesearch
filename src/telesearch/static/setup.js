import { api } from "./api.js";

const STEPS = ["accounts", "code", "password", "done"];
const find = (id) => document.getElementById(id);

function show(step) {
  for (const name of STEPS) find(name).hidden = name !== step;
  find("intro").hidden = step !== "accounts";
  find(step).querySelector(step === "done" ? "h2" : "input:enabled")?.focus();
}

function showProblem(message) {
  find("problem-text").textContent = message ?? "";
  find("problem").hidden = !message;
}

// Says which values exist. The server never sends the values themselves.
function describeFields({ fields, next, problem }) {
  const complete = !Object.values(fields).includes("missing");
  // With a problem, such as no internet, nobody knows if the sign-in still works.
  find("signed-out").hidden = !(complete && next === "accounts" && !problem);
  for (const [name, place] of Object.entries(fields)) {
    const input = find("accounts").elements[name];
    input.required = place === "missing";
    input.disabled = place === "environment";
    if (place === "saved") input.placeholder = "Saved. Leave empty to keep it";
    if (place === "environment") input.placeholder = "Set by an environment variable";
  }
}

// Sends one form, then moves on to the step the server names.
async function send(form, path) {
  const body = Object.fromEntries(new FormData(form));
  const buttons = form.querySelectorAll("button");
  const main = form.querySelector(".primary");
  const label = main.textContent;
  showProblem();
  buttons.forEach((button) => (button.disabled = true));
  main.textContent = "One moment...";
  try {
    const { next } = await api("POST", path, body);
    if (next !== form.id) form.reset(); // do not keep secrets in the page
    show(next);
  } catch (error) {
    showProblem(error.message);
  } finally {
    buttons.forEach((button) => (button.disabled = false));
    main.textContent = label;
  }
}

function sendOnSubmit(id, path) {
  const form = find(id);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    send(form, path);
  });
}

sendOnSubmit("accounts", "/api/setup/accounts");
sendOnSubmit("code", "/api/setup/code");
sendOnSubmit("password", "/api/setup/password");
find("new-code").addEventListener("click", () => {
  find("code").reset(); // the old code is of no use any more
  send(find("code"), "/api/setup/new-code");
});

async function showAccounts() {
  describeFields(await api("GET", "/api/setup"));
  show("accounts");
}
for (const button of document.querySelectorAll(".back")) {
  button.addEventListener("click", () => {
    showProblem();
    showAccounts().catch((error) => showProblem(error.message));
  });
}

try {
  const status = await api("GET", "/api/setup"); // asks Telegram, so it can take a while
  describeFields(status);
  show(status.next); // after a reload this can be the code or the password
  showProblem(status.problem?.message);
} catch (error) {
  showProblem(error.message);
} finally {
  find("checking").hidden = true;
}
