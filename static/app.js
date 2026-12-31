"use strict";

const refreshButton = document.getElementById("refresh");
const summary = document.getElementById("summary");
const checked = document.getElementById("checked");
const errorBox = document.getElementById("error");
const deviceList = document.getElementById("devices");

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
    element("span", "time", online ? `${device.response_ms} ms` : "No response"),
  );

  const card = element("li", "device");
  card.append(
    element("h2", "", device.name),
    element("p", "address", `${device.host}:${device.port}`),
    result,
  );
  return card;
}

function showDevices(data) {
  const devices = data.devices;
  const online = devices.filter((device) => device.status === "online").length;
  summary.textContent = devices.length
    ? `${online} of ${devices.length} online`
    : "No devices yet. Add some to config.json, then restart LANtern.";
  checked.textContent = `Checked at ${new Date(data.checked_at).toLocaleTimeString()}`;
  deviceList.replaceChildren(...devices.map(deviceCard));
}

async function refresh() {
  refreshButton.disabled = true;
  refreshButton.textContent = "Checking…";
  summary.textContent = "Checking devices…";
  errorBox.hidden = true;

  try {
    const response = await fetch("/api/status", { cache: "no-store" });
    if (!response.ok) throw new Error(`Server returned ${response.status}`);
    showDevices(await response.json());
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
  }
}

refreshButton.addEventListener("click", refresh);
refresh();
