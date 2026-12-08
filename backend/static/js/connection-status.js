(() => {
  "use strict";

  const status = document.getElementById("connection-status");
  if (!status) return;

  let hideTimer;

  function showStatus(message, state) {
    window.clearTimeout(hideTimer);
    status.classList.toggle("is-offline", state === "offline");
    status.classList.toggle("is-online", state === "online");
    status.textContent = message;
    status.hidden = false;
  }

  function reportOffline() {
    showStatus(
      "Your browser reports that this device is offline. Map tiles, map data and route searches need a connection.",
      "offline"
    );
  }

  function reportOnline() {
    showStatus(
      "Your browser reports a connection again. Retry route search; reload the page to retry any map layers that failed.",
      "online"
    );
    hideTimer = window.setTimeout(() => {
      status.hidden = true;
    }, 9000);
  }

  window.addEventListener("offline", reportOffline);
  window.addEventListener("online", reportOnline);

  if (!navigator.onLine) reportOffline();
})();
