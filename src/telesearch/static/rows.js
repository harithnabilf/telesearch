// Draws listings as table rows. Everything that comes from a Telegram post is
// added as text, never as HTML, because anyone can write a post.

const numbers = new Intl.NumberFormat("en-MY");
const relativeDays = new Intl.RelativeTimeFormat("en", { numeric: "auto" });
const shortDate = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", year: "numeric" });
const fullDate = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short" });

export function element(tag, properties = {}, ...children) {
  const node = document.createElement(tag);
  for (const [name, value] of Object.entries(properties)) {
    if (name.includes("-")) node.setAttribute(name, value);
    else node[name] = value;
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

export function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", "icon");
  const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
  use.setAttribute("href", `#icon-${name}`);
  svg.append(use);
  return svg;
}

export function count(number, one, many = `${one}s`) {
  return `${numbers.format(number)} ${number === 1 ? one : many}`;
}

function describeType(listing) {
  if (!listing.storeys) return listing.property_type;
  const type = listing.property_type;
  return `${listing.storeys}-storey ${type === "Semi-D" ? type : type.toLowerCase()}`;
}

function describeDay(iso) {
  const date = new Date(iso);
  const midnight = (day) => new Date(day.getFullYear(), day.getMonth(), day.getDate());
  const days = Math.round((midnight(date) - midnight(new Date())) / 86_400_000);
  if (days < -13) return shortDate.format(date);
  const words = relativeDays.format(Math.min(days, 0), "day");
  return words[0].toUpperCase() + words.slice(1);
}

function outsideLink(text, href) {
  return element("a", { href, target: "_blank", rel: "noopener noreferrer", className: "outside" }, text);
}

// Two lines in one cell. `name` places the cell on small screens.
function cell(name, first, second) {
  const missing = first === null || first === undefined || first === "";
  const td = element("td", { className: `cell-${name}` });
  if (missing && !second) td.classList.add("missing");
  td.append(element("div", {}, missing ? element("span", { className: "dash" }, "–") : first));
  if (second) td.append(element("div", { className: "second" }, second));
  return td;
}

// A number with a unit that only shows on small screens, where there is no
// column heading.
function withUnit(value, one, many) {
  if (!value) return null;
  const unit = value === "Studio" ? "" : String(value) === "1" ? ` ${one}` : ` ${many}`;
  return element("span", {}, String(value), element("span", { className: "unit" }, unit));
}

function price(listing) {
  if (listing.price === null) return element("span", { className: "no-price" }, "No price given");
  return element("strong", {}, `RM ${numbers.format(listing.price)}`);
}

function size(listing) {
  const area = (value) => `${numbers.format(value)} sqft`;
  if (listing.built_up_sqft) {
    return [area(listing.built_up_sqft), listing.land_sqft && `Land ${numbers.format(listing.land_sqft)}`];
  }
  return [listing.land_sqft && `Land ${area(listing.land_sqft)}`, null];
}

// Returns the row and the hidden row below it with the original post.
export function buildRows(listing, isOpen, actions) {
  const name = `${describeType(listing)}, ${listing.location}`;
  const detailsId = `post-${listing.id}`;

  const expand = element(
    "button",
    { type: "button", className: "icon-button expand", title: "Original post", "aria-expanded": String(isOpen), "aria-controls": detailsId, "aria-label": `Original post: ${name}` },
    element("span", { className: "unit" }, "Original post"),
    icon("chevron"),
  );
  const star = element(
    "button",
    { type: "button", className: "icon-button star", title: listing.starred ? "Remove star" : "Star", "aria-pressed": String(listing.starred), "aria-label": `Star: ${name}` },
    icon("star"),
  );
  const unavailable = element("input", { type: "checkbox", checked: !listing.available, "aria-label": `Unavailable: ${name}` });

  const row = element("tr", { className: "listing" });
  row.classList.toggle("unavailable", !listing.available);
  row.append(
    element("td", { className: "cell-expand" }, expand),
    element("td", { className: "cell-star" }, star),
    cell("price", price(listing), element("span", { className: `tag ${listing.kind}` }, listing.kind === "sale" ? "For sale" : listing.price ? "Rent per month" : "For rent")),
    cell("type", describeType(listing), listing.lot),
    cell("location", listing.location),
    cell("beds", withUnit(listing.bedrooms, "bed", "beds")),
    cell("baths", withUnit(listing.bathrooms, "bath", "baths")),
    cell("size", ...size(listing)),
    cell("tenure", listing.tenure, listing.land_title),
    cell("contact", listing.contact_name ?? listing.contact_number, listing.whatsapp && outsideLink("WhatsApp", listing.whatsapp)),
    cell("posted", describeDay(listing.posted_at), listing.link && outsideLink("Open post", listing.link)),
    element("td", { className: "cell-status" }, element("label", { className: "check" }, unavailable, " Unavailable")),
  );

  const details = element("tr", { className: "details", id: detailsId, hidden: !isOpen }, element("td", { colSpan: 12 }, buildDetails(listing)));

  function toggle() {
    details.hidden = !details.hidden;
    expand.setAttribute("aria-expanded", String(!details.hidden));
    actions.onToggle(listing.id, !details.hidden);
  }
  expand.addEventListener("click", toggle);
  row.addEventListener("click", (event) => {
    const selecting = String(window.getSelection()) !== "";
    if (!selecting && !event.target.closest("a, button, label, input")) toggle();
  });
  star.addEventListener("click", () => actions.onMark(listing, { starred: !listing.starred }));
  unavailable.addEventListener("change", () => actions.onMark(listing, { available: !unavailable.checked }));
  return [row, details];
}

function buildDetails(listing) {
  const facts = {
    Group: listing.chat_title,
    Posted: fullDate.format(new Date(listing.posted_at)),
    Edited: listing.edited_at && fullDate.format(new Date(listing.edited_at)),
    Phone: listing.contact_number && `+${listing.contact_number}`,
    Tenure: [listing.tenure, listing.land_title].filter(Boolean).join(", "),
  };
  const list = element("dl", { className: "facts" });
  for (const [label, value] of Object.entries(facts)) {
    if (value) list.append(element("div", {}, element("dt", {}, label), element("dd", {}, value)));
  }
  return element("div", { className: "post" }, element("p", { className: "post-text" }, listing.text), list);
}
