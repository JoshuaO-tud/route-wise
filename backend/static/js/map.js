(() => {
  "use strict";

  const origin = [53.3498, -6.2603];
  const map = L.map("map", { zoomControl: false }).setView(origin, 13);
  L.control.zoom({ position: "bottomright" }).addTo(map);
  L.tileLayer("https://tile.openstreetmap.de/{z}/{x}/{y}.png", {
    attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap contributors</a> · Tiles by <a href="https://www.openstreetmap.de/">FOSSGIS / OpenStreetMap Deutschland</a>', maxZoom: 19
  }).addTo(map);

  const styles = {
    "lighting-assets": { pointToLayer: (_feature, latlng) => L.circleMarker(latlng, { radius: 5, color: "#b97922", weight: 1.5, fillColor: "#edbd68", fillOpacity: 0.9 }) },
    "footfall-counters": { pointToLayer: (_feature, latlng) => L.circleMarker(latlng, { radius: 6, color: "#286da8", weight: 2, fillColor: "#77b8e8", fillOpacity: 0.95 }) },
    "street-segments": { style: feature => ({ color: ["yes", "automatic"].includes(feature.properties?.lit_value) ? "#327d65" : "#9a9b8c", weight: 4, opacity: 0.8, lineCap: "round" }) },
    "avoidance-areas": { style: { color: "#b76057", weight: 2, fillColor: "#d77f73", fillOpacity: 0.22 } }
  };
  const layers = new Map();
  const routeLayers = L.layerGroup().addTo(map);
  const status = document.getElementById("data-status");
  const pointStatus = document.getElementById("route-points-status");
  const findButton = document.getElementById("find-route");
  const setPointsButton = document.getElementById("set-route-points");
  const drawAvoidButton = document.getElementById("draw-avoid-area");
  const apiPaths = { "lighting-assets": "/api/lighting-assets/", "footfall-counters": "/api/footfall-counters/", "street-segments": "/api/street-segments/", "avoidance-areas": "/api/avoidance-areas/" };
  let routePoints = [];
  let pointMarkers = [];
  let avoidPolygons = [];
  let avoidLayers = [];
  let pickingRoute = false;
  let drawingAvoid = false;
  let dragStart = null;
  let lastDragPoint = null;
  let draftRectangle = null;

  function popup(feature, layer) {
    const props = feature.properties || {};
    const content = document.createElement("div");
    const title = document.createElement("p");
    title.className = "feature-title";
    title.textContent = props.name || props.source_id || props.asset_type || "Mapped feature";
    const meta = document.createElement("p");
    meta.className = "feature-meta";
    meta.textContent = props.lit_value ? `Lighting tag: ${props.lit_value}` : props.highway ? `Path type: ${props.highway}` : props.category || props.asset_type || (props.user_type ? `Pedestrian counter location · ${props.user_type}` : "Source record");
    content.append(title, meta);
    layer.bindPopup(content);
  }

  async function loadLayer(name, path, options) {
    try {
      const response = await fetch(path, { headers: { Accept: "application/geo+json, application/json" } });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      layers.set(name, L.geoJSON(data, { ...options, onEachFeature: popup }));
      return data.features?.length || 0;
    } catch (error) {
      console.error(`Could not load ${name}:`, error);
      return null;
    }
  }

  Promise.all(Object.entries(apiPaths).map(([name, path]) => loadLayer(name, path, styles[name])))
    .then(counts => {
      document.querySelectorAll("[data-layer]").forEach(input => input.addEventListener("change", () => {
        const layer = layers.get(input.dataset.layer);
        if (layer && input.checked) layer.addTo(map);
        else if (layer) map.removeLayer(layer);
      }));
      const loaded = counts.filter(count => count !== null).length;
      const total = counts.reduce((sum, count) => sum + (count || 0), 0);
      status.textContent = loaded === counts.length ? `${total} mapped features available across ${loaded} layers.` : `Some map data could not be loaded (${loaded} of ${counts.length} layers).`;
    });

  function refreshPointStatus(message) {
    if (message) pointStatus.textContent = message;
    else if (routePoints.length === 0) pointStatus.textContent = "No route points selected. Select Set route points to begin.";
    else if (routePoints.length === 1) pointStatus.textContent = "Start selected. Click your destination on the map.";
    else pointStatus.textContent = "Start and destination selected. Find route is ready.";
    findButton.disabled = routePoints.length !== 2;
  }

  function removeDraftRectangle() {
    if (draftRectangle) map.removeLayer(draftRectangle);
    draftRectangle = null;
    dragStart = null;
    lastDragPoint = null;
    map.dragging.enable();
  }

  function clearRoutePoints() {
    routePoints = [];
    pointMarkers.forEach(marker => map.removeLayer(marker));
    pointMarkers = [];
    routeLayers.clearLayers();
    document.getElementById("route-results").replaceChildren();
    refreshPointStatus();
  }

  setPointsButton.addEventListener("click", event => {
    pickingRoute = !pickingRoute;
    drawingAvoid = false;
    removeDraftRectangle();
    event.currentTarget.textContent = pickingRoute ? "Click map to set points…" : "Set route points";
    drawAvoidButton.textContent = avoidPolygons.length ? "Add another avoid area" : "Draw an area to avoid";
    map.getContainer().classList.toggle("map-picking", pickingRoute);
    if (pickingRoute) refreshPointStatus("Click your starting point, then click your destination.");
    else refreshPointStatus();
  });

  drawAvoidButton.addEventListener("click", event => {
    if (!drawingAvoid && avoidPolygons.length >= 3) {
      refreshPointStatus("You can add up to three avoid areas. Find a route or change your selected areas.");
      return;
    }
    drawingAvoid = !drawingAvoid;
    pickingRoute = false;
    removeDraftRectangle();
    clearRoutePoints();
    setPointsButton.textContent = "Set route points";
    event.currentTarget.textContent = drawingAvoid ? "Drag an area on the map…" : avoidPolygons.length ? "Add another avoid area" : "Draw an area to avoid";
    map.getContainer().classList.toggle("map-picking", drawingAvoid);
    refreshPointStatus(drawingAvoid
      ? "Click and hold, drag to size the red area, then release to save it."
      : "Choose Set route points and select a start and destination.");
  });

  map.on("mousedown", event => {
    if (!drawingAvoid || (event.originalEvent && event.originalEvent.button !== 0)) return;
    dragStart = event.latlng;
    lastDragPoint = event.latlng;
    draftRectangle = L.rectangle(L.latLngBounds(dragStart, dragStart), {
      color: "#b23d36", weight: 2, fillColor: "#d94e45", fillOpacity: 0.28, dashArray: "5 4", interactive: false
    }).addTo(map);
    map.dragging.disable();
  });

  map.on("mousemove", event => {
    if (!dragStart || !draftRectangle) return;
    lastDragPoint = event.latlng;
    draftRectangle.setBounds(L.latLngBounds(dragStart, lastDragPoint));
  });

  function finishAvoidDrag() {
    if (!dragStart || !draftRectangle) return;
    const start = dragStart;
    const end = lastDragPoint || dragStart;
    const bounds = L.latLngBounds(start, end);
    const distance = bounds.getNorthEast().distanceTo(bounds.getSouthWest());
    if (distance < 10) {
      removeDraftRectangle();
      refreshPointStatus("That area was too small. Drag a larger rectangle and release to save it.");
      return;
    }
    draftRectangle.setBounds(bounds);
    const geometry = draftRectangle.toGeoJSON().geometry;
    draftRectangle.setStyle({ color: "#b23d36", weight: 2, fillColor: "#d94e45", fillOpacity: 0.2, dashArray: null });
    draftRectangle.options.interactive = true;
    avoidPolygons.push(geometry);
    avoidLayers.push(draftRectangle);
    draftRectangle = null;
    dragStart = null;
    lastDragPoint = null;
    map.dragging.enable();
    drawingAvoid = false;
    map.getContainer().classList.remove("map-picking");
    drawAvoidButton.textContent = avoidPolygons.length >= 3 ? "Three avoid areas selected" : "Add another avoid area";
    refreshPointStatus("Avoid area saved. Now set your route points and find a route.");
  }

  document.addEventListener("mouseup", finishAvoidDrag);

  map.on("click", event => {
    if (!pickingRoute) return;
    const point = [event.latlng.lat, event.latlng.lng];
    if (routePoints.length >= 2) {
      routePoints = [];
      pointMarkers.forEach(marker => map.removeLayer(marker));
      pointMarkers = [];
      routeLayers.clearLayers();
      document.getElementById("route-results").replaceChildren();
    }
    routePoints.push(point);
    pointMarkers.push(L.marker(point).addTo(map).bindTooltip(routePoints.length === 1 ? "Start" : "Destination").openTooltip());
    refreshPointStatus();
    if (routePoints.length === 2) {
      pickingRoute = false;
      setPointsButton.textContent = "Change route points";
      map.getContainer().classList.remove("map-picking");
    }
  });

  function showRouteResult(route, layer) {
    const results = document.getElementById("route-results");
    const card = document.createElement("article");
    card.className = "route-result-card";
    card.tabIndex = 0;
    const title = document.createElement("strong");
    title.textContent = route.label;
    const stats = document.createElement("p");
    stats.textContent = `${route.distance_km} km · ${route.duration_min} min`;
    const evidence = route.evidence;
    const data = evidence.mapped_lighting_tag_length_m;
    const unknownPct = evidence.route_length_m ? Math.round(data.unknown_or_unmapped_m / evidence.route_length_m * 100) : 100;
    const context = document.createElement("p");
    context.textContent = `${Math.round(data.tagged_lit_m)} m tagged lit · ${unknownPct}% unknown or unmapped`;
    const note = document.createElement("small");
    note.textContent = evidence.avoidance_intersections.length ? `Crosses ${evidence.avoidance_intersections.length} mapped avoidance area(s).` : "No mapped avoidance areas intersect this route.";
    card.append(title, stats, context, note);
    card.addEventListener("click", () => {
      routeLayers.eachLayer(item => item.setStyle({ weight: 4, opacity: 0.65 }));
      layer.setStyle({ weight: 7, opacity: 1 });
      map.fitBounds(layer.getBounds(), { padding: [35, 35] });
    });
    results.append(card);
  }

  findButton.addEventListener("click", async () => {
    const results = document.getElementById("route-results");
    results.replaceChildren();
    routeLayers.clearLayers();
    findButton.disabled = true;
    findButton.textContent = "Finding routes…";
    refreshPointStatus("Searching for routes…");
    try {
      const response = await fetch("/api/routes/plan/", {
        method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json" },
        body: JSON.stringify({
          origin: { lat: routePoints[0][0], lon: routePoints[0][1] },
          destination: { lat: routePoints[1][0], lon: routePoints[1][1] },
          mode: document.getElementById("route-mode").value,
          prefer_lit: document.getElementById("prefer-lit").checked,
          avoid_polygons: avoidPolygons
        })
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "No route is available for those points. Try different locations or a smaller avoid area.");
      if (!Array.isArray(data.routes) || data.routes.length === 0) throw new Error("No route is available for those points. Try different locations or a smaller avoid area.");
      data.routes.forEach((route, index) => {
        const layer = L.geoJSON(route.geometry, { style: { color: index === 0 ? "#176b57" : "#548da0", weight: 4, opacity: 0.7, dashArray: index === 0 ? null : "7 7" } }).addTo(routeLayers);
        showRouteResult(route, layer);
      });
      refreshPointStatus(`${data.routes.length} route${data.routes.length === 1 ? "" : "s"} found. Select a result to focus it on the map.`);
    } catch (error) {
      const message = document.createElement("p");
      message.className = "route-error";
      message.textContent = error.message;
      results.append(message);
      refreshPointStatus(error.message);
    } finally {
      findButton.textContent = "Find route";
      findButton.disabled = routePoints.length !== 2;
    }
  });

  document.getElementById("recenter").addEventListener("click", () => map.setView(origin, 13));
  map.on("zoomend", () => { document.getElementById("zoom-label").textContent = `Zoom ${map.getZoom()}`; });
  refreshPointStatus();
})();


