import { api, ApiError } from "./api.js";
import { buildRows, count, element, icon } from "./rows.js";

const POLL_EVERY = 500; // milliseconds
const NEEDS_SETUP = ["setup", "signed_out", "wrong_keys", "gemini_key"];
const DEMO_PLACES = ["Seksyen 7 Shah Alam", "Seksyen 13", "Setia Alam"];

const find = (id) => document.getElementById(id);
const filters = find("filters");

const state = {
  demo: false,
  query: "",
  sort: "price",
  descending: false,
  found: null, // the last answer from /api/listings
  job: null, // the last answer from /api/search
  open: new Set(), // ids of listings with their post showing
  drawn: new Map(), // id -> { json, rows }, so unchanged rows stay as they are
  request: 0,
  timer: null,
};

// ---- Listings ----

async function loadListings() {
  const request = ++state.request;
  const wanted = new URLSearchParams({ query: state.query, sort: state.sort, descending: state.descending });
  for (const [name, value] of new FormData(filters)) {
    if (name === "max_price") {
      if (Number(value) > 0) wanted.set(name, Math.floor(Number(value)));
    } else if (value) {
      wanted.set(name, value === "on" ? "true" : value);
    }
  }
  const found = await api("GET", `/api/listings?${wanted}`);
  if (request !== state.request) return; // a newer request is on its way
  state.found = found;
  drawListings();
}

function drawListings() {
  const { listings, total, property_types: types } = state.found;
  const hidden = total - listings.length;

  find("results").hidden = total === 0;
  find("results-title").textContent =
    count(listings.length, "listing") + (state.query ? ` in ${state.query}` : " with a star");
  find("hidden-count").textContent = hidden ? `${hidden} more hidden by the filters` : "";
  find("show-all").hidden = hidden === 0;
  drawPropertyTypes(types);
  drawSort();
  drawRows(listings);
  drawEmpty();
}

function drawRows(listings) {
  const focused = document.activeElement;
  const drawn = new Map();
  for (const listing of listings) {
    const json = JSON.stringify(listing);
    const before = state.drawn.get(listing.id);
    const rows = before?.json === json ? before.rows : buildRows(listing, state.open.has(listing.id), { onMark: mark, onToggle: remember });
    drawn.set(listing.id, { json, rows });
  }
  state.drawn = drawn;
  find("table").hidden = listings.length === 0;
  find("rows").replaceChildren(...[...drawn.values()].flatMap((item) => item.rows));
  if (focused?.isConnected) focused.focus({ preventScroll: true });
}

function remember(id, isOpen) {
  if (isOpen) state.open.add(id);
  else state.open.delete(id);
}

async function mark(listing, change) {
  try {
    await api("PATCH", `/api/listings/${listing.id}`, change);
    await loadListings();
    // The row was drawn again, so put the focus back on the same control.
    const row = state.drawn.get(listing.id)?.rows[0];
    row?.querySelector("starred" in change ? ".star" : ".cell-status input").focus({ preventScroll: true });
  } catch (error) {
    showProblem(error);
    state.drawn.delete(listing.id); // undo the tick in the checkbox
    drawListings();
  }
}

function drawPropertyTypes(types) {
  const select = filters.elements.property_type;
  const chosen = select.value;
  if (chosen && !(chosen in types)) types = { ...types, [chosen]: 0 };
  select.replaceChildren(
    element("option", { value: "" }, "Any"),
    ...Object.entries(types).map(([type, number]) => element("option", { value: type }, `${type} (${number})`)),
  );
  select.value = chosen;
}

function drawSort() {
  for (const heading of document.querySelectorAll("th[data-sort]")) {
    const active = heading.dataset.sort === state.sort;
    const button = heading.querySelector("button");
    button.classList.toggle("down", active && state.descending);
    if (active) heading.setAttribute("aria-sort", state.descending ? "descending" : "ascending");
    else heading.removeAttribute("aria-sort");
  }
  find("sort").value = `${state.sort} ${state.descending ? "down" : "up"}`;
}

function drawEmpty() {
  const { listings, total } = state.found;
  const search = state.job?.state;
  let title = "";
  let text = "";
  if (total > 0 && listings.length === 0) {
    title = "The filters hide every listing";
    const saved = count(total, "listing") + (state.query ? " saved for this place" : " with a star");
    text = `${saved}. Change the filters or choose "Show all".`;
  } else if (total === 0 && !state.query) {
    title = "Search the groups you are in";
    text = "Type a place. TeleSearch looks through your Telegram groups and lists the homes for sale and for rent.";
  } else if (total === 0 && search !== "done") {
    title = "Nothing saved for this place yet";
    text = search === "running"
      ? "Listings appear here as posts are read."
      : search
        ? "The search on Telegram did not finish."
        : "Choose Search to look on Telegram.";
  } else if (total === 0) {
    title = `No listings for ${state.query}`;
    const elsewhere = state.job.elsewhere;
    text = elsewhere
      ? `The posts that mention it have ${count(elsewhere, "listing")}, but in other places.`
      : state.demo
        ? "The demo only has a few places in Shah Alam."
        : "Try a shorter name, such as only the section or the building.";
  }
  find("empty").hidden = !title;
  find("empty-title").textContent = title;
  find("empty-text").textContent = text;
}

// ---- The search on Telegram ----

async function startSearch() {
  clearTimeout(state.timer);
  hideProblem();
  state.job = { state: "running", step: "searching", found: 0 };
  drawJob();
  try {
    await loadListings(); // what is already saved shows at once
    state.job = await api("POST", "/api/search", { query: state.query });
  } catch (error) {
    state.job = null;
    drawJob();
    throw error;
  }
  await follow();
}

async function follow() {
  clearTimeout(state.timer);
  const before = state.job;
  const job = await api("GET", "/api/search");
  if (job?.query !== state.query) {
    // Another tab started a search, which ended this one.
    state.job = null;
    await loadListings();
    drawJob();
    return;
  }
  state.job = job;
  const changed = job.id !== before?.id || job.revision !== before.revision || job.state !== before.state;
  if (changed) await loadListings();
  drawJob();
  if (job.state === "running") state.timer = setTimeout(() => attempt(follow), POLL_EVERY);
}

function drawJob() {
  const job = state.job;
  const running = job?.state === "running";
  find("progress").hidden = !running;
  find("summary").hidden = !job || running || (job.state === "failed" && !job.found);
  if (!job) return;

  if (running) {
    const reading = job.step === "reading";
    const done = job.read + job.unread;
    // The free Gemini limit can hold requests back for up to a minute.
    const waiting = job.waiting > 2 ? `. Waiting for Gemini, about ${job.waiting} s` : "";
    find("progress-text").textContent = reading
      ? `Reading ${done} of ${job.to_read} new posts${waiting}`
      : `Searching Telegram. ${count(job.found, "post")} found so far`;
    const bar = find("progress-bar");
    if (reading && job.to_read) {
      bar.max = job.to_read;
      bar.value = done;
    } else {
      bar.removeAttribute("value"); // length not known yet
    }
    announce(!reading ? "Searching Telegram" : waiting ? "Waiting for Gemini" : `Reading ${job.to_read} new posts`);
    return;
  }

  if (job.problem) {
    const partly = job.state === "done" ? " Some posts may be missing from this list." : "";
    showProblem(new ApiError(job.problem.message + partly, job.problem.code));
  }
  const ending = {
    cancelled: "Search stopped. What was read is saved.",
    failed: "The search did not finish.",
    done: `Searched Telegram in ${Math.max(1, Math.round(job.seconds))} s.`,
  }[job.state];
  find("summary-text").textContent = `${ending} ${count(job.found, "post")} found, ${count(job.new_listings, "new listing")}.`;
  drawSummaryDetails(job);
  announce(job.state === "failed" ? "" : find("summary-text").textContent);
}

function drawSummaryDetails(job) {
  const lines = [
    ["Posts found on Telegram", `${job.found}${job.limit_reached ? " (stopped at the limit)" : ""}`],
    ["Reposts left out", job.reposts],
    ["Skipped: wanted ads, link lists, other places", job.skipped],
    ["Already read in an earlier search", job.saved],
    ["Read now", job.read],
    ["Turned out not to be a listing", job.not_listings],
    ["Listings in other places, not shown", job.elsewhere],
    ["Could not be read, tried again next time", job.unread],
    ["Gemini requests", job.requests],
    ["Gemini tokens", `${job.input_tokens.toLocaleString("en")} in, ${job.output_tokens.toLocaleString("en")} out`],
  ];
  find("summary-details").replaceChildren(
    ...lines.map(([label, value]) => element("div", {}, element("dt", {}, label), element("dd", {}, String(value)))),
  );
}

function announce(text) {
  const place = find("announcement");
  if (place.textContent !== text) place.textContent = text;
}

// ---- Problems ----

function showProblem(error) {
  if (!(error instanceof ApiError)) throw error;
  find("problem-text").textContent = error.message;
  find("problem-setup").hidden = !NEEDS_SETUP.includes(error.code);
  find("problem-retry").hidden = NEEDS_SETUP.includes(error.code) || !state.query;
  find("problem").hidden = false;
}

function hideProblem() {
  find("problem").hidden = true;
}

// Runs an action and shows what went wrong, if anything did.
async function attempt(action) {
  try {
    await action();
  } catch (error) {
    if (error.code === "stopped") find("progress").hidden = true;
    showProblem(error);
  }
}

// ---- Page address and saved filters ----

function readAddress() {
  state.query = new URLSearchParams(location.search).get("q")?.trim() ?? "";
  state.job = null;
  find("query").value = state.query;
  document.title = state.query ? `${state.query} - TeleSearch` : "TeleSearch";
}

async function openAddress() {
  clearTimeout(state.timer);
  readAddress();
  hideProblem();
  const job = await api("GET", "/api/search");
  if (job?.query === state.query) state.job = job; // still running, or just ended
  await loadListings();
  drawJob();
  if (state.job) await follow();
}

function searchFor(query) {
  const address = `/?${new URLSearchParams({ q: query })}`;
  if (address !== location.pathname + location.search) history.pushState(null, "", address);
  readAddress();
  attempt(startSearch);
}

// Filters survive a reload, but not a new tab.
function saveFilters() {
  const values = Object.fromEntries(new FormData(filters));
  sessionStorage.setItem("view", JSON.stringify({ values, sort: state.sort, descending: state.descending }));
}

function restoreFilters() {
  const view = JSON.parse(sessionStorage.getItem("view") ?? "null");
  if (!view) return;
  state.sort = view.sort;
  state.descending = view.descending;
  const type = view.values.property_type;
  if (type) filters.elements.property_type.append(element("option", { value: type }, type));
  for (const control of filters.elements) {
    if (control.type === "checkbox") control.checked = control.name in view.values;
    else if (control.name) filters.elements[control.name].value = view.values[control.name] ?? "";
  }
}

function changeView() {
  saveFilters();
  attempt(loadListings);
}

function sortBy(sort, descending) {
  state.sort = sort;
  state.descending = descending;
  changeView();
}

// ---- Controls ----

find("search").addEventListener("submit", (event) => {
  event.preventDefault();
  const query = find("query").value.trim();
  if (query) searchFor(query);
});
find("stop").addEventListener("click", () => attempt(async () => {
  await api("DELETE", "/api/search");
  await follow();
}));
find("problem-retry").addEventListener("click", () => attempt(startSearch));
find("show-all").addEventListener("click", () => {
  filters.reset();
  filters.elements.hide_unavailable.checked = false;
  changeView();
});
find("filters-toggle").addEventListener("click", (event) => {
  const open = filters.classList.toggle("open");
  event.currentTarget.setAttribute("aria-expanded", String(open));
});
let typing;
filters.addEventListener("input", (event) => {
  if (event.target.id === "sort") {
    const [sort, direction] = event.target.value.split(" ");
    sortBy(sort, direction === "down");
    return;
  }
  clearTimeout(typing);
  typing = setTimeout(changeView, 150);
});
filters.addEventListener("submit", (event) => event.preventDefault());
for (const heading of document.querySelectorAll("th[data-sort]")) {
  const button = element("button", { type: "button" }, heading.textContent, icon("up"));
  button.addEventListener("click", () => {
    const sort = heading.dataset.sort;
    const newestFirst = sort === "posted";
    sortBy(sort, sort === state.sort ? !state.descending : newestFirst);
  });
  heading.replaceChildren(button);
}
addEventListener("popstate", () => attempt(openAddress));

// In the demo, links would lead to people and groups that do not exist.
document.addEventListener("click", (event) => {
  if (state.demo && event.target.closest("a.outside")) {
    event.preventDefault();
    showProblem(new ApiError("This is made-up demo data, so the link leads nowhere.", "demo"));
    find("problem-retry").hidden = true;
  }
});

function showDemo() {
  find("demo-label").hidden = false;
  find("setup-link").hidden = true;
  const examples = find("examples");
  examples.hidden = false;
  for (const place of DEMO_PLACES) {
    const button = element("button", { type: "button", className: "link" }, place);
    button.addEventListener("click", () => searchFor(place));
    examples.append(" ", button);
  }
}

attempt(async () => {
  restoreFilters();
  state.demo = (await api("GET", "/api/state")).demo;
  if (state.demo) showDemo();
  await openAddress();
  if (!state.query) find("query").focus();
});
