// Leaflet comes with the build (it used to be loaded from unpkg.com at run time: a slow or blocked CDN meant a blank map with no message).
// The map code uses the global `L`, so it is set here, and this file is imported before the app (see main.jsx).
import L from 'leaflet';
import 'leaflet/dist/leaflet.css';

window.L = L;
