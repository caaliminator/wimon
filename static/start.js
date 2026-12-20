/* ==================================================================== START */
initMap();
openPage((location.hash || "#overview").slice(1));
window.addEventListener("hashchange", () => { const p = location.hash.slice(1); if (p !== page) openPage(p); });
refresh();
setInterval(refresh, POLL_MS);
