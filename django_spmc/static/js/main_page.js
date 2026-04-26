import 'ol/ol.css';
import Map from 'ol/Map';
import { Tile as TileLayer, Vector as VectorLayer } from 'ol/layer';
import { Fill, Stroke, Style } from 'ol/style';
import View from 'ol/View';
import OSM from 'ol/source/OSM';
import XYZ from 'ol/source/XYZ';
import Vector from 'ol/source/Vector';
import * as d3 from 'd3';
import GeoJSON from 'ol/format/GeoJSON';
import Select from 'ol/interaction/Select';
import { click } from 'ol/events/condition';
import { getCenter } from 'ol/extent';
import { SelectEvent } from 'ol/interaction/Select';
import Control from 'ol/control/Control';
import { defaults as defaultControls } from 'ol/control/defaults';

/**
Constants & State =================================================================================================
*/
const distance_matrix = [];
const polygons_ids = [];
let last_assigned_id = null;
let currentSelectedFeature = null; // Global selection state shared across both maps
let currentBaseLayerIndex = 0; // 0 = SentinelRGB, 1..N = Misc Tiles

let fill_opacity = 0.6

// Build a fast lookup map for land class keys (runs once on load)
const landClassKeyMap = {};
if (typeof land_classes !== 'undefined') {
    land_classes.forEach(lc => {
        // Normalize to uppercase for consistent matching (handles 'a' and 'A')
        landClassKeyMap[lc.key.toUpperCase()] = lc;
    });
}

// Cache polygon centroids once on load: { id: [x, y] }
const polygonCentroids = {};

/**
Misc functions ====================================================================================================
*/
function hexToRgba(hex, alpha) {
    // Handle null/undefined/empty
    if (!hex) return [0, 0, 0, 0];

    // Remove # if present
    let cleanHex = hex.replace('#', '');

    // Handle shorthand hex (e.g., "F00")
    if (cleanHex.length === 3) {
        cleanHex = cleanHex.split('').map(c => c + c).join('');
    }

    // Validate length
    if (cleanHex.length !== 6) return [0, 0, 0, 0];

    const r = parseInt(cleanHex.substring(0, 2), 16);
    const g = parseInt(cleanHex.substring(2, 4), 16);
    const b = parseInt(cleanHex.substring(4, 6), 16);

    if (isNaN(r) || isNaN(g) || isNaN(b)) return [0, 0, 0, 0];

    return [r, g, b, alpha];
}

function list2geojson(list) {
    return {
        type: 'FeatureCollection',
        srid: 3857,
        features: list.map((segment) => ({
            type: 'Feature',
            geometry: JSON.parse(segment.features),
            properties: {
                id: segment.id,
                land_class_id: segment.user_land_class_id,
                color: segment.color || null,
            },
        })),
    };
}

/**
Custom Control: Vector Toggle =====================================================================================
*/
class VectorToggleControl extends Control {
    constructor(opt_options) {
        const options = opt_options || {};

        const button = document.createElement('button');
        button.innerHTML = '👁️';
        button.title = 'Toggle Superpixel Overlay';

        // Initial state: assume visible
        button.className = 'active';

        const element = document.createElement('div');
        element.className = 'vector-toggle-control ol-unselectable ol-control';
        element.appendChild(button);

        super({
            element: element,
            target: options.target,
        });

        this.button = button;
        // Bind handleToggle to ensure 'this' refers to the control instance
        this.handleToggle = this.handleToggle.bind(this);
        button.addEventListener('click', this.handleToggle, false);
    }

    // Override setMap to initialize state based on the actual map layer visibility
    setMap(map) {
        super.setMap(map);
        if (map) {
            const vectorLayer = map.getLayers().getArray().find(l => l.get('name') === 'Vector');
            if (vectorLayer) {
                const isVisible = vectorLayer.getVisible();
                this.updateButtonState(isVisible);
            }
        }
    }

    updateButtonState(isVisible) {
        if (isVisible) {
            this.button.classList.add('active');
            this.button.innerHTML = '👁️';
        } else {
            this.button.classList.remove('active');
            this.button.innerHTML = '🚫';
        }
    }

    handleToggle() {
        const map = this.getMap();
        if (!map) return;

        const vectorLayer = map.getLayers().getArray().find(l => l.get('name') === 'Vector');
        if (!vectorLayer) return;

        const newVisibility = !vectorLayer.getVisible();
        vectorLayer.setVisible(newVisibility);

        this.updateButtonState(newVisibility);
    }
}

/**
Prepare miscellaneous layers =====================================================================================
*/
let misc_layers = Object.getOwnPropertyNames(misc_tiles).map((key) => {
    console.log(misc_tiles[key].path);
    return new TileLayer({
        name: misc_tiles[key].name,
        visible: false,
        source: new XYZ({ url: misc_tiles[key].path }),
    });
});

let sentinel_layers_names = Object.getOwnPropertyNames(misc_tiles).map((key) => misc_tiles[key].name);
sentinel_layers_names = ['SentinelRGB'].concat(sentinel_layers_names);

let allowed_layer_digits = [];
for (let i = 0; i < sentinel_layers_names.length; i++) {
    allowed_layer_digits.push('Digit' + (i + 1));
    allowed_layer_digits.push('Numpad' + (i + 1));
}

/**
Initiate maps ====================================================================================================
*/
const map_sentinel = new Map({
    target: 'map-sentinel',
    controls: defaultControls().extend([new VectorToggleControl()]),
    layers: [
        new TileLayer({ name: 'OSM', source: new OSM() }),
        new TileLayer({ name: 'SentinelRGB', source: new XYZ({ url: tile_source }) }),
    ].concat(misc_layers),
    view: new View({ center: map_center, zoom: 15 }),
});

const map_sat = new Map({
    target: 'map-sat',
    controls: defaultControls().extend([new VectorToggleControl()]),
    layers: [
        new TileLayer({
            name: 'ESRI',
            visible: true,
            source: new XYZ({
                url: 'https://server.arcgisonline.com/arcgis/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}',
            }),
        }),
    ],
    view: new View({ center: map_center, zoom: 15 }),
});

// Synchronize maps
map_sentinel.on('moveend', function () {
    map_sat.getView().setZoom(map_sentinel.getView().getZoom() + 1);
    map_sat.getView().setCenter(map_sentinel.getView().getCenter());
});
map_sat.on('moveend', function () {
    map_sentinel.getView().setZoom(map_sat.getView().getZoom() - 1);
    map_sentinel.getView().setCenter(map_sat.getView().getCenter());
});

/**
Map layers visibility handlers ====================================================================================
*/
function getLayerByName(map, name) {
    return map.getLayers().getArray().find(l => l.get('name') === name) || null;
}

function setLayerVisibilityByName(map, name, visibility) {
    const layer = getLayerByName(map, name);
    if (layer) layer.setVisible(visibility);
}

function swap_misc_layers(name) {
    // Find the index of the requested layer
    const newIndex = sentinel_layers_names.indexOf(name);
    if (newIndex !== -1) {
        currentBaseLayerIndex = newIndex;
    }
    map_sentinel.getLayers().forEach(function (layer) {
        if (layer.get('name') === name) {
            setLayerVisibilityByName(map_sentinel, name, true);
        } else if (layer.get('name') !== 'OSM' && layer.get('name') !== 'Vector') {
            setLayerVisibilityByName(map_sentinel, layer.get('name'), false);
        }
    });
}
window.swap_misc_layers = swap_misc_layers;

// Helper to switch to next/prev base layer with arrow keys
function cycleBaseLayer(direction) {
    // direction: 1 for next (down), -1 for prev (up)
    let newIndex = currentBaseLayerIndex + direction;

    // Wrap around
    if (newIndex < 0) newIndex = sentinel_layers_names.length - 1;
    if (newIndex >= sentinel_layers_names.length) newIndex = 0;

    const newName = sentinel_layers_names[newIndex];
    swap_misc_layers(newName);
}

function swap_sat_layers(index) {
    if (index === 9) setLayerVisibilityByName(map_sat, 'ESRI', true);
    if (index === 0) setLayerVisibilityByName(map_sat, 'ESRI', false); // Placeholder for future provider
}
window.swap_sat_layers = swap_sat_layers;

/**
Selection handlers (Dual Interaction Pattern) =====================================================================
*/
const selectSentinel = new Select({ condition: click, multi: false });
const selectSat = new Select({ condition: click, multi: false });

const highlightStyle = new Style({
    fill: new Fill({ color: 'rgba(255, 255, 255, 0)' }),
    stroke: new Stroke({ color: 'rgba(255, 255, 255, 1)', width: 2 }),
    zIndex: 100,
});

function handleSelect(event) {
    if (event.selected.length > 0) {
        const feature = event.selected[0];

        // Deselect previous
        if (currentSelectedFeature && currentSelectedFeature !== feature) {
            currentSelectedFeature.setStyle(undefined);
        }

        currentSelectedFeature = feature;
        feature.setStyle(highlightStyle);

        // Center both maps
        const ext = feature.getGeometry().getExtent();
        const cntr = getCenter(ext);
        map_sentinel.getView().setCenter(cntr);
        map_sat.getView().setCenter(cntr);
    } else {
        // Clicked on empty space
        if (currentSelectedFeature) {
            currentSelectedFeature.setStyle(undefined);
            currentSelectedFeature = null;
        }
    }
}

selectSentinel.on('select', handleSelect);
selectSat.on('select', handleSelect);

map_sentinel.addInteraction(selectSentinel);
map_sat.addInteraction(selectSat);

/**
Class assignment handlers =========================================================================================
*/
function send_update(obj) {
    fetch(api_upd_url, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf_token },
        body: JSON.stringify({ upd: obj }),
    })
        .then((res) => { if (!res.ok) throw new Error('Network error'); return res.json(); })
        .then((res) => console.log('Saved:', res))
        .catch((err) => console.error('Save error:', err));
}

function assign_class(id, color) {
    if (!currentSelectedFeature) return;

    currentSelectedFeature.set('land_class_id', id);
    currentSelectedFeature.set('color', color);
    currentSelectedFeature.setStyle(undefined); // Revert to layer style to show new color

    send_update([{
        superpixel_id: currentSelectedFeature.get('id'),
        class_id: id,
        scene_id: scene_id,
    }]);

    last_assigned_id = currentSelectedFeature.get('id');
    currentSelectedFeature = null;

    // Clear interaction collections
    selectSentinel.getFeatures().clear();
    selectSat.getFeatures().clear();
}
window.assign_class = assign_class;


/**
Add keydown listeners =============================================================================================
*/
let isNavigatingViaKeyboard = false;

document.addEventListener('keydown', function (event) {
    // 1. Handle Space specifically first
    // if (event.ctrlKey && event.code === 'Space') {
    if (event.code === 'Space') {
        event.preventDefault(); // Prevent page scroll
        event.stopPropagation(); // Stop other listeners
        isNavigatingViaKeyboard = true;
        select_next_poly();
        return; // Exit early
    }

    // Reset flag after a short delay if needed, or handle other keys
    isNavigatingViaKeyboard = false;

    // 2. Handle Ctrl+ArrowUp / Ctrl+ArrowDown (Switch Base Layers)
    if (!event.ctrlKey && (event.code === 'ArrowUp' || event.code === 'ArrowDown')) {
        event.preventDefault(); // Prevent page scroll
        const direction = event.code === 'ArrowDown' ? 1 : -1;
        cycleBaseLayer(direction);
        return;
    }

    // 3. Handle sattelites providers layers swap
    if (event.code === 'Digit9' || event.code === 'Numpad9') { swap_sat_layers(9); return; }
    if (event.code === 'Digit0' || event.code === 'Numpad0') { swap_sat_layers(0); return; }

    // 4. Handle Left Arrow (Previous Polygon)
    if (event.code === 'ArrowLeft') {
        event.preventDefault();
        return_to_last_assigned();
        return;
    }
    // 5. Zoom map with ctr + arrow
    if (event.ctrlKey && (event.code === 'ArrowUp' || event.code === 'ArrowDown')) {
        event.preventDefault();
        const zoomDelta = event.code === 'ArrowUp' ? 1 : -1;

        // Zoom both maps
        const currentZoom = map_sentinel.getView().getZoom();
        map_sentinel.getView().setZoom(currentZoom + zoomDelta);
        // Note: map_sat zoom is synchronized via moveend event, but we can also set it directly
        // to ensure immediate feedback if synchronization lag occurs.
        // map_sat.getView().setZoom(currentZoom + zoomDelta + 1);
        return;
    }
    // 6. Assign class with keys
    const pressedKey = event.key.toUpperCase();
    if (landClassKeyMap[pressedKey] && (!event.altKey)) {
        event.preventDefault();
        const lc = landClassKeyMap[pressedKey];
        assign_class(lc.id, lc.color);
        return;
    }
});
/**
Add vector map (Shared Source) ====================================================================================
*/

// Activate loading overlay
const loadingOverlay = document.getElementById('map-loading-overlay');
if (loadingOverlay) {
    loadingOverlay.classList.add('active');
    document.body.classList.add('loading-active');
}

d3.json(api_get_url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-CSRFToken': csrf_token },
    body: JSON.stringify({ srid: 3857, scene_id: scene_id, algo_id: algo_id }),
}).then(function (data) {
    let geojson = list2geojson(data);

    // SHARED SOURCE: Both maps will reference the exact same feature objects
    const vectorSource = new Vector({ features: new GeoJSON().readFeatures(geojson) });

    const baseStyle = function (feature) {
        let color = feature.get('color');
        return new Style({
            stroke: new Stroke({ color: color || '#333333', width: 1 }),
            fill: new Fill({ color: color ? hexToRgba(color, fill_opacity) : [0, 0, 0, 0] }),
        });
    };

    const vectorLayerSentinel = new VectorLayer({ name: 'Vector', source: vectorSource, style: baseStyle });
    const vectorLayerSat = new VectorLayer({ name: 'Vector', source: vectorSource, style: baseStyle });

    map_sentinel.addLayer(vectorLayerSentinel);
    map_sat.addLayer(vectorLayerSat);

    // Ensure initial state matches default (visible)
    vectorLayerSentinel.setVisible(true);
    vectorLayerSat.setVisible(true);

    // ✅ Precompute centroids once (O(N))
    vectorSource.getFeatures().forEach(f => {
        const ext = f.getGeometry().getExtent();
        polygonCentroids[f.get('id')] = getCenter(ext);
    });

    // Deactivate loading overlay
    if (loadingOverlay) {
        loadingOverlay.classList.remove('active');
        document.body.classList.remove('loading-active');
    }
});

/**
Distance handling ==================================================================================================
*/
/**
Find closest unassigned polygon using cached centroids (O(N) per call)
*/
function findClosestUnassignedPolygon(polygons, referenceId) {
    // Fallback if no reference or reference not in cache
    if (!referenceId || !polygonCentroids[referenceId]) {
        return polygons.find(p => p.get('land_class_id') === null) || null;
    }

    const refCenter = polygonCentroids[referenceId];
    let closestPoly = null;
    let minDistSq = Infinity;

    for (const poly of polygons) {
        if (poly.get('land_class_id') === null) {
            const center = polygonCentroids[poly.get('id')];
            if (center) {
                // Squared Euclidean distance (avoids Math.sqrt for performance)
                const dx = center[0] - refCenter[0];
                const dy = center[1] - refCenter[1];
                const distSq = dx * dx + dy * dy;

                if (distSq < minDistSq) {
                    minDistSq = distSq;
                    closestPoly = poly;
                }
            }
        }
    }
    return closestPoly;
}

/**
Next polygon selection ============================================================================================
*/

let modal_full = document.getElementById('no-unassigned-poly-modal');
let btn_close = document.getElementById('no-unassigned-poly-modal-close');
if (btn_close) btn_close.addEventListener('click', () => { modal_full.style.display = 'none'; });

function select_next_poly() {
    const polygons_lyr = getLayerByName(map_sentinel, 'Vector');
    if (!polygons_lyr) return;

    const polygons = polygons_lyr.getSource().getFeatures();
    let target = null;

    if (last_assigned_id === null) {
        // First assignment: pick any unassigned polygon
        target = polygons.find(p => p.get('land_class_id') === null);
    } else {
        // Find closest unassigned to last assigned
        target = findClosestUnassignedPolygon(polygons, last_assigned_id);
    }

    if (!target) {
        if (modal_full) modal_full.style.display = 'block';
        return;
    }

    // Clear previous selection
    if (currentSelectedFeature) currentSelectedFeature.setStyle(undefined);
    selectSentinel.getFeatures().clear();
    selectSat.getFeatures().clear();

    // Select new target
    currentSelectedFeature = target;
    target.setStyle(highlightStyle);

    // Center maps
    const ext = target.getGeometry().getExtent();
    const cntr = getCenter(ext);
    map_sentinel.getView().setCenter(cntr);
    map_sat.getView().setCenter(cntr);
}
window.select_next_poly = select_next_poly;

document.addEventListener('keydown', function (event) {
    if (event.ctrlKey && event.code === 'Space') select_next_poly();
});


function return_to_last_assigned() {
    // Stop if there is no last assigned
    if (last_assigned_id === null) return;

    // Get polygons
    let polygons_lyr = getLayerByName(map_sentinel, 'Vector');
    if (!polygons_lyr) return;
    let polygons = polygons_lyr.getSource().getFeatures();

    // Revert currently selected
    if (currentSelectedFeature) currentSelectedFeature.setStyle(undefined);
    selectSentinel.getFeatures().clear();
    selectSat.getFeatures().clear();

    // Revert to last assigned
    const target = polygons.filter(p => p.get('id') === last_assigned_id)[0];
    currentSelectedFeature = target;
    target.setStyle(highlightStyle);

    const ext = target.getGeometry().getExtent();
    map_sentinel.getView().setCenter(getCenter(ext));
    map_sat.getView().setCenter(getCenter(ext));
}

/**
 Floating help button ==================================================================
*/
window.addEventListener('DOMContentLoaded', () => {
    const helpBtn = document.getElementById('help-btn');
    const helpModal = document.getElementById('help-modal');
    const closeModalBtn = document.getElementById('help-modal-close');

    if (helpBtn && helpModal && closeModalBtn) {
        // Open Modal
        helpBtn.addEventListener('click', () => {
            helpModal.classList.add('active');
        });

        // Close Modal via Button
        closeModalBtn.addEventListener('click', () => {
            helpModal.classList.remove('active');
        });

        // Close Modal via Click Outside
        helpModal.addEventListener('click', (e) => {
            if (e.target === helpModal) {
                helpModal.classList.remove('active');
            }
        });

        // Close Modal via Escape Key
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && helpModal.classList.contains('active')) {
                helpModal.classList.remove('active');
            }
        });
    }
});