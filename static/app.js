"use strict";

const refreshButton = document.getElementById("refresh");
const headline = document.getElementById("headline");
const summary = document.getElementById("summary");
const checked = document.getElementById("checked");
const announce = document.getElementById("announce");
const demoNote = document.getElementById("demo");
const legend = document.getElementById("legend");
const deviceList = document.getElementById("devices");
const deviceTemplate = document.getElementById("device");

let refreshSeconds = 30; // Replaced by the server's setting after the first check.
let timer;
let checking = false;
let shownDevices = ""; // Which devices are on the page, to know when to rebuild it.
let items = []; // The page element for each device, in config order.

// textContent shows names as plain text, so config values can never run as HTML.
// Skipping unchanged text stops screen readers from repeating themselves.
function setText(node, text) {
  if (node.textContent !== text) node.textContent = text;
}

function svgElement(tag, attributes) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  return node;
}

// 1 ms or less is full brightness, then dimmer with every tenfold slowdown.
function brightness(responseMs) {
  return Math.min(1, Math.max(0.2, 1 - 0.27 * Math.log10(Math.max(1, responseMs))));
}

function updateDevice(item, device) {
  const online = device.status === "online";
  item.classList.toggle("online", online);
  item.classList.toggle("offline", !online);
  if (online) item.style.setProperty("--light", brightness(device.response_ms));
  setText(item.querySelector(".status"), online ? "Online" : "Offline");
  setText(item.querySelector(".detail"), online ? `${device.response_ms} ms` : device.error);
}

// Groups appear in config order, with ungrouped devices last.
function buildGroups(devices) {
  const groups = new Map();
  devices.forEach((device, index) => {
    if (!groups.has(device.group)) groups.set(device.group, []);
    groups.get(device.group).push(index);
  });
  const names = [...groups.keys()].filter((name) => name !== null);
  if (groups.has(null)) names.push(null);

  items = [];
  let order = 0;
  const sections = names.map((name) => {
    const section = document.createElement("section");
    section.className = "group";
    section.style.setProperty("--count", groups.get(name).length);
    const heading = document.createElement("h2");
    heading.textContent = name ?? (names.length > 1 ? "Ungrouped" : "Devices");
    if (names.length === 1 && name === null) heading.className = "sr-only";
    section.append(heading);
    const list = document.createElement("ul");
    for (const index of groups.get(name)) {
      const device = devices[index];
      const item = deviceTemplate.content.firstElementChild.cloneNode(true);
      item.querySelector("h3").textContent = device.name;
      item.querySelector(".address").textContent =
        device.port === null ? device.host : `${device.host}:${device.port}`;
      item.style.setProperty("--order", order++);
      items[index] = item;
      list.append(item);
    }
    section.append(list);
    return section;
  });
  deviceList.replaceChildren(...sections);

  // Hang them dark first, then light them in turn.
  hangLanterns();
  deviceList.classList.add("lighting");
  devices.forEach((device, index) => updateDevice(items[index], device));
  setTimeout(() => deviceList.classList.remove("lighting"), items.length * 110 + 700);
}

// Draw a sagging wire above each row and lower every lantern to meet it.
function hangLanterns() {
  for (const list of deviceList.querySelectorAll("ul")) {
    const width = list.clientWidth;
    const sag = Math.min(30, 8 + width * 0.035); // Deeper would reach the names.
    const rows = new Set();
    for (const item of list.querySelectorAll("li")) {
      const position = (item.offsetLeft + item.offsetWidth / 2) / width;
      item.style.setProperty("--drop", `${4 * sag * position * (1 - position)}px`);
      rows.add(item.offsetTop);
    }

    const wires = svgElement("svg", { class: "string", "aria-hidden": "true" });
    for (const y of rows) {
      wires.append(
        svgElement("path", { d: `M0 ${y}Q${width / 2} ${y + 2 * sag} ${width} ${y}` }),
        svgElement("circle", { cx: 0, cy: y, r: 4 }),
        svgElement("circle", { cx: width, cy: y, r: 4 }),
      );
    }
    list.querySelector(".string")?.remove();
    list.prepend(wires);
  }
}

function headlineFor(devices) {
  const offline = devices.filter((device) => device.status !== "online");
  if (!devices.length) return "No devices yet";
  if (!offline.length) return devices.length === 1 ? `${devices[0].name} is online` : "Everything is online";
  if (offline.length === 1) return `${offline[0].name} is offline`;
  if (offline.length === devices.length) return "Everything is offline";
  if (offline.length > 3) return `${offline.length} devices are offline`;
  const names = offline.map((device) => device.name);
  return `${names.slice(0, -1).join(", ")} and ${names.at(-1)} are offline`;
}

function showDevices(data) {
  refreshSeconds = data.refresh_seconds;
  demoNote.hidden = !data.demo;
  const devices = data.devices;
  const online = devices.filter((device) => device.status === "online").length;

  setText(headline, headlineFor(devices));
  setText(summary, devices.length
    ? `${online} of ${devices.length} online`
    : "Add some to config.json, then restart LANtern.");
  setText(checked, `Checked at ${new Date(data.checked_at).toLocaleTimeString()}`
    + (refreshSeconds ? `, and again every ${refreshSeconds} seconds` : ""));
  legend.hidden = online < 2;

  const identity = JSON.stringify(devices.map((d) => [d.name, d.group, d.host, d.port]));
  if (identity !== shownDevices) {
    shownDevices = identity;
    buildGroups(devices);
  } else {
    // Same devices as before: update them in place, so only real changes move.
    devices.forEach((device, index) => updateDevice(items[index], device));
    hangLanterns(); // Rows can move when a reason appears or disappears.
  }
}

// Automatic checks run quietly: the page only changes once results arrive.
async function refresh({ quiet = false } = {}) {
  if (checking) return;
  checking = true;
  clearTimeout(timer);
  if (!quiet) {
    // Unlike "disabled", this keeps keyboard focus on the button.
    refreshButton.setAttribute("aria-disabled", "true");
    refreshButton.textContent = "Checking…";
    deviceList.classList.add("checking");
  }

  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    showDevices(await response.json());
    deviceList.classList.remove("stale");
    if (!quiet) announce.textContent = checked.textContent;
  } catch (error) {
    console.error(error);
    setText(headline, "LANtern stopped responding");
    setText(summary, "Make sure app.py is still running, then press Check now."
      + (items.length ? " The lanterns below show the last successful check." : ""));
    deviceList.classList.add("stale");
    if (!quiet) announce.textContent = `No answer at ${new Date().toLocaleTimeString()}`;
  } finally {
    refreshButton.removeAttribute("aria-disabled");
    refreshButton.textContent = "Check now";
    deviceList.classList.remove("checking");
    checking = false;
    scheduleRefresh();
  }
}

// Pause while the tab is hidden, so an unseen dashboard sends no traffic.
function scheduleRefresh() {
  clearTimeout(timer);
  if (refreshSeconds && !document.hidden) {
    timer = setTimeout(() => refresh({ quiet: true }), refreshSeconds * 1000);
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else if (refreshSeconds) refresh({ quiet: true });
});

new ResizeObserver(hangLanterns).observe(deviceList);
refreshButton.addEventListener("click", () => refresh());
refresh();
