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
const scanButton = document.getElementById("scan");
const scanStatus = document.getElementById("scan-status");
const hiddenDevices = document.getElementById("hidden-devices");
const editor = document.getElementById("editor");
const editorName = document.getElementById("editor-name");
const editorGroup = document.getElementById("editor-group");
const editorError = document.getElementById("editor-error");

let refreshSeconds = 30; // Replaced by the server's setting after the first check.
let timer;
let checking = false;
let checkAgain = false; // Something changed during a check, so its answer is old.
let scanning = false;
let canEdit = false;
let editing; // The device shown in the editor.
let shownDevices = ""; // Which devices are on the page, to know when to rebuild it.
let items = []; // The page element for each device, in config order.

// textContent shows names as plain text, so names from the config or from other
// devices can never run as HTML.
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
    section.dataset.group = name ?? "";
    const heading = document.createElement("h2");
    const allFound = groups.get(name).every((index) => devices[index].id !== null);
    heading.textContent = name
      ?? (names.length === 1 ? "Devices" : allFound ? "Found on your network" : "Ungrouped");
    if (names.length === 1 && name === null) heading.className = "sr-only";
    section.append(heading);
    const list = document.createElement("ul");
    for (const index of groups.get(name)) {
      const device = devices[index];
      const item = deviceTemplate.content.firstElementChild.cloneNode(true);
      item.querySelector(".device-name").textContent = device.name;
      item.querySelector(".badge").hidden = !device.new;
      item.querySelector(".address").textContent =
        device.port === null ? device.host : `${device.host}:${device.port}`;
      if (canEdit && device.id !== null) {
        const edit = item.querySelector(".edit");
        edit.hidden = false;
        edit.dataset.id = device.id;
        edit.setAttribute("aria-label", `Edit ${device.name}`);
        edit.addEventListener("click", () => openEditor(device));
      }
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

function showScan(scan) {
  scanning = Boolean(scan?.scanning);
  scanStatus.hidden = !scan;
  scanButton.hidden = !scan || !canEdit;
  scanButton.textContent = scanning ? "Scanning…" : "Scan now";
  if (scanning) scanButton.setAttribute("aria-disabled", "true");
  else scanButton.removeAttribute("aria-disabled");
  if (!scan) return;
  const where = scan.network ?? "your network";
  if (scanning) setText(scanStatus, `Looking for devices on ${where}…`);
  else if (scan.error) setText(scanStatus, `${scan.error}.`);
  else if (scan.last_scan) {
    setText(scanStatus, `Scanned ${where} at ${new Date(scan.last_scan).toLocaleTimeString()}`);
  }
}

function showHidden(devices) {
  hiddenDevices.hidden = !devices.length;
  setText(hiddenDevices.querySelector("summary"), `Hidden devices (${devices.length})`);
  hiddenDevices.querySelector("ul").replaceChildren(...devices.map((device) => {
    const item = document.createElement("li");
    const name = document.createElement("span");
    name.textContent = device.name === device.host || !device.host
      ? device.name : `${device.name} (${device.host})`;
    item.append(name);
    if (canEdit) {
      const show = document.createElement("button");
      show.type = "button";
      show.className = "quiet";
      show.textContent = "Show again";
      show.setAttribute("aria-label", `Show ${device.name} again`);
      show.addEventListener("click", async () => {
        try {
          await saveDevice(device, { hidden: false });
          await refresh({ quiet: true });
          focusDevice(device.id);
        } catch (error) {
          announce.textContent = error.message;
          show.textContent = "Could not show it. Try again";
        }
      });
      item.append(show);
    }
    return item;
  }));
}

function emptyMessage(scan) {
  if (!scan) return "Add some to config.json, then restart LANtern.";
  if (scan.scanning) return "The first scan takes a few seconds.";
  return "No device answered the scan. The guide explains what can hide them.";
}

function showDevices(data) {
  canEdit = data.can_edit;
  refreshSeconds = data.refresh_seconds;
  demoNote.hidden = !data.demo;
  const devices = data.devices;
  const online = devices.filter((device) => device.status === "online").length;

  showScan(data.scan);
  setText(headline, !devices.length && scanning ? "Looking for your devices…" : headlineFor(devices));
  setText(summary, devices.length
    ? `${online} of ${devices.length} online`
    : emptyMessage(data.scan));
  setText(checked, `Checked at ${new Date(data.checked_at).toLocaleTimeString()}`
    + (refreshSeconds ? `, and again every ${refreshSeconds} seconds` : ""));
  legend.hidden = online < 2;

  const identity = JSON.stringify([canEdit, data.hidden,
    devices.map((d) => [d.id, d.name, d.group, d.host, d.port, d.new])]);
  if (identity !== shownDevices) {
    shownDevices = identity;
    showHidden(data.hidden);
    buildGroups(devices);
  } else {
    // Same devices as before: update them in place, so only real changes move.
    devices.forEach((device, index) => updateDevice(items[index], device));
    hangLanterns(); // Rows can move when a reason appears or disappears.
  }
}

async function send(path, data) {
  let response;
  try {
    response = await fetch(path, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    });
  } catch {
    throw new Error("LANtern did not answer. Make sure app.py is still running.");
  }
  if (!response.ok) throw new Error(`${(await response.json()).error}.`);
}

function saveDevice(device, changes) {
  return send("/api/device", {
    id: device.id, name: device.custom_name, group: device.group, hidden: false, ...changes,
  });
}

// Saving redraws the lanterns, so put keyboard users back where they were.
function focusDevice(id) {
  const target = deviceList.querySelector(`.edit[data-id="${id}"]`)
    ?? (hiddenDevices.hidden ? refreshButton : hiddenDevices.querySelector("summary"));
  target.focus();
}

function openEditor(device) {
  editing = device;
  document.getElementById("editor-title").textContent = `Edit ${device.name}`;
  document.getElementById("editor-address").textContent = device.host ?? "";
  editorName.value = device.custom_name ?? "";
  editorName.placeholder = device.custom_name ? "" : device.name;
  editorGroup.value = device.group ?? "";
  const names = [...deviceList.querySelectorAll("section")].map((section) => section.dataset.group);
  document.getElementById("groups").replaceChildren(
    ...names.filter(Boolean).map((name) => new Option(name, name)));
  editorError.textContent = "";
  editor.showModal();
}

async function saveEditor(changes) {
  const { id } = editing;
  try {
    await saveDevice(editing, changes);
  } catch (error) {
    editorError.textContent = error.message;
    return;
  }
  editor.close();
  await refresh({ quiet: true });
  focusDevice(id);
}

// Automatic checks run quietly: the page only changes once results arrive.
function refresh(options) {
  if (checking) {
    checkAgain = true;
    return checking;
  }
  checking = check(options).finally(() => { checking = false; }).then(() => {
    if (!checkAgain) return scheduleRefresh();
    checkAgain = false;
    return refresh({ quiet: true });
  });
  return checking;
}

async function check({ quiet = false } = {}) {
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
  }
}

// Pause while the tab is hidden, so an unseen dashboard sends no traffic.
function scheduleRefresh() {
  clearTimeout(timer);
  const seconds = scanning ? 3 : refreshSeconds; // Show new devices soon after a scan.
  if (seconds && !document.hidden) {
    timer = setTimeout(() => refresh({ quiet: true }), seconds * 1000);
  }
}

document.addEventListener("visibilitychange", () => {
  if (document.hidden) clearTimeout(timer);
  else if (refreshSeconds || scanning) refresh({ quiet: true });
});

new ResizeObserver(hangLanterns).observe(deviceList);
refreshButton.addEventListener("click", () => {
  if (!checking) refresh();
});
scanButton.addEventListener("click", async () => {
  if (scanning) return;
  try {
    await send("/api/scan", {});
    await refresh({ quiet: true });
  } catch (error) {
    setText(scanStatus, error.message);
  }
});
editor.querySelector("form").addEventListener("submit", (event) => {
  event.preventDefault();
  saveEditor({ name: editorName.value, group: editorGroup.value });
});
document.getElementById("editor-hide").addEventListener("click", () => saveEditor({ hidden: true }));
document.getElementById("editor-cancel").addEventListener("click", () => editor.close());
refresh();
