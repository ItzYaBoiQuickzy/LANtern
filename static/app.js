"use strict";

const refreshButton = document.getElementById("refresh");
const summary = document.getElementById("summary");
const checked = document.getElementById("checked");
const errorBox = document.getElementById("error");
const demoNote = document.getElementById("demo");
const deviceList = document.getElementById("devices");

let refreshSeconds = 30; // Replaced by the server's setting after the first check.
let timer;
let checking = false;

// textContent shows names as plain text, so config values can never run as HTML.
function element(tag, className, text = "") {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = text;
  return node;
}

function deviceCard(device) {
  const online = device.status === "online";
  const result = element("div", "result");
  result.append(
    element("span", `status ${online ? "online" : "offline"}`, online ? "Online" : "Offline"),
    element("span", "detail", online ? `${device.response_ms} ms` : device.error),
  );

  const card = element("li", "device");
  card.append(
    element("h3", "", device.name),
    element("p", "address", `${device.host}:${device.port}`),
    result,
  );
  return card;
}

// Groups appear in config order, with ungrouped devices last.
function groupSections(devices) {
  const groups = new Map();
  for (const device of devices) {
    if (!groups.has(device.group)) groups.set(device.group, []);
    groups.get(device.group).push(device);
  }
  const names = [...groups.keys()].filter((name) => name !== null);
  if (groups.has(null)) names.push(null);

  return names.map((name) => {
    const section = element("section", "group");
    if (names.length > 1 || name !== null) {
      section.append(element("h2", "", name ?? "Ungrouped"));
    }
    const list = element("ul", "");
    list.append(...groups.get(name).map(deviceCard));
    section.append(list);
    return section;
  });
}

function showDevices(data) {
  refreshSeconds = data.refresh_seconds;
  demoNote.hidden = !data.demo;
  const devices = data.devices;
  const online = devices.filter((device) => device.status === "online").length;
  summary.textContent = devices.length
    ? `${online} of ${devices.length} online`
    : "No devices yet. Add some to config.json, then restart LANtern.";
  checked.textContent = `Checked at ${new Date(data.checked_at).toLocaleTimeString()}`
    + (refreshSeconds ? `, refreshes every ${refreshSeconds} s` : "");
  deviceList.replaceChildren(...groupSections(devices));
}

// Automatic checks run quietly: the page only changes once results arrive.
async function refresh({ quiet = false } = {}) {
  if (checking) return;
  checking = true;
  clearTimeout(timer);
  if (!quiet) {
    refreshButton.disabled = true;
    refreshButton.textContent = "Checking…";
    summary.textContent = "Checking devices…";
    errorBox.hidden = true;
  }

  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    showDevices(await response.json());
    errorBox.hidden = true;
    deviceList.classList.remove("stale");
  } catch (error) {
    console.error(error);
    const hasOldResults = deviceList.children.length > 0;
    summary.textContent = "Could not check devices";
    errorBox.textContent = "LANtern is not responding. Make sure app.py is still running, then press Refresh."
      + (hasOldResults ? " The results below are from the last successful check." : "");
    errorBox.hidden = false;
    deviceList.classList.add("stale");
  } finally {
    refreshButton.disabled = false;
    refreshButton.textContent = "Refresh";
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

refreshButton.addEventListener("click", () => refresh());
refresh();
