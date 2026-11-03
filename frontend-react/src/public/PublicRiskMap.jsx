import { useEffect, useRef } from 'react';
import L from 'leaflet';
import 'leaflet.heat';

import {
  getRainfallDisplayValue,
  getRiskColor,
  getSemanticRiskLevelLabel,
  normalizeDistrictToken
} from '../shared/formatters';

export default function PublicRiskMap({ geojson, districts, selectedKey, onSelect }) {
  const mapContainerRef = useRef(null);
  const mapRef = useRef(null);
  const layerStateRef = useRef({
    geojsonLayer: null,
    heatOverlay: null,
    layersControl: null,
    legendControl: null,
    layerByKey: new Map()
  });

  useEffect(() => {
    if (!mapContainerRef.current || mapRef.current) {
      return undefined;
    }

    const map = L.map(mapContainerRef.current).setView([-6.225, 106.925], 11);

    L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a> contributors',
      maxZoom: 19
    }).addTo(map);

    L.control.scale({ imperial: false }).addTo(map);
    mapRef.current = map;

    return () => {
      map.remove();
      mapRef.current = null;
    };
  }, []);

  useEffect(() => {
    if (!mapRef.current || !geojson?.features?.length || !districts.length) {
      return;
    }

    const map = mapRef.current;
    const state = layerStateRef.current;
    const districtLookup = new Map(districts.map(district => [normalizeDistrictToken(district.name), district]));

    state.geojsonLayer?.remove();
    state.heatOverlay?.remove();
    state.layersControl?.remove();
    state.legendControl?.remove();
    state.layerByKey = new Map();

    const getFeatureStyle = feature => {
      const featureKey = normalizeDistrictToken(feature?.properties?.name || '');
      const district = districtLookup.get(featureKey);

      return {
        fillColor: district ? getRiskColor(district) : '#94a3b8',
        weight: 1.4,
        color: '#ffffff',
        dashArray: '3',
        fillOpacity: 0.76
      };
    };

    const popupContent = district => {
      const forecastText = district.forecastLabel || 'Prediksi aktif';
      const semanticRiskLabel = getSemanticRiskLevelLabel(district);
      const riskInfo = semanticRiskLabel ? `<br>Tingkat risiko: ${semanticRiskLabel}` : '';
      const drainageInfo = district.drainageCondition ? `<br>Drainase: ${district.drainageCondition}` : '';

      return `
        <strong>${district.label}</strong><br>
        ${forecastText}: ${getRainfallDisplayValue(district)}
        ${drainageInfo}
        ${riskInfo}
      `;
    };

    state.geojsonLayer = L.geoJSON(geojson, {
      style: getFeatureStyle,
      onEachFeature: (feature, layer) => {
        const key = normalizeDistrictToken(feature?.properties?.name || '');
        const district = districtLookup.get(key);

        if (!district) {
          return;
        }

        state.layerByKey.set(key, layer);
        layer.bindPopup(popupContent(district));
        layer.on({
          mouseover: event => {
            event.target.setStyle({
              weight: 3,
              color: '#17324d',
              fillOpacity: 0.9
            });

            if (!L.Browser.ie && !L.Browser.opera && !L.Browser.edge) {
              event.target.bringToFront();
            }
          },
          mouseout: () => {
            state.geojsonLayer?.eachLayer(eachLayer => {
              eachLayer.setStyle(getFeatureStyle(eachLayer.feature));
            });
          },
          click: () => {
            onSelect(key);
            layer.openPopup();
          }
        });
      }
    }).addTo(map);

    const heatPoints = districts.map(district => {
      const layer = state.layerByKey.get(normalizeDistrictToken(district.name));
      const center = layer?.getBounds?.().getCenter?.();
      return center ? [center.lat, center.lng, Number(district.riskScore) || 0] : null;
    }).filter(Boolean);

    const heatLayer = L.heatLayer(heatPoints, {
      radius: 42,
      blur: 30,
      minOpacity: 0.4,
      maxZoom: 13,
      gradient: {
        0.2: '#2f9e44',
        0.55: '#f0c419',
        1: '#e03131'
      }
    });

    const labelLayer = L.layerGroup(
      districts.map(district => {
        const layer = state.layerByKey.get(normalizeDistrictToken(district.name));
        const center = layer?.getBounds?.().getCenter?.();

        if (!center) {
          return null;
        }

        const marker = L.circleMarker(center, {
          radius: 7,
          weight: 1.5,
          color: '#ffffff',
          fillColor: getRiskColor(district),
          fillOpacity: 0.98
        });

        marker.bindTooltip(district.label, {
          permanent: true,
          direction: 'top',
          offset: [0, -12],
          className: 'heat-label'
        });
        marker.bindPopup(popupContent(district));
        marker.on('click', () => onSelect(normalizeDistrictToken(district.name)));
        return marker;
      }).filter(Boolean)
    );

    state.heatOverlay = L.layerGroup([heatLayer, labelLayer]).addTo(map);

    state.layersControl = L.control.layers(
      {},
      {
        'Peta Tematik Risiko': state.geojsonLayer,
        'Overlay Heatmap + Label': state.heatOverlay
      },
      { collapsed: true }
    ).addTo(map);

    state.legendControl = L.control({ position: 'bottomright' });
    state.legendControl.onAdd = () => {
      const container = L.DomUtil.create('div', 'map-risk-legend');
      container.innerHTML = `
        <strong>Legenda Risiko</strong>
        <ul>
          <li><span class="map-risk-legend-swatch level-1"></span>Level 1: Sangat Rendah</li>
          <li><span class="map-risk-legend-swatch level-2"></span>Level 2: Ringan</li>
          <li><span class="map-risk-legend-swatch level-3"></span>Level 3: Sedang</li>
          <li><span class="map-risk-legend-swatch level-4"></span>Level 4: Tinggi</li>
        </ul>
      `;
      L.DomEvent.disableClickPropagation(container);
      return container;
    };
    state.legendControl.addTo(map);

    const bounds = state.geojsonLayer.getBounds();
    if (bounds.isValid()) {
      map.fitBounds(bounds, { padding: [26, 26] });
    }
  }, [geojson, districts, onSelect]);

  useEffect(() => {
    if (!mapContainerRef.current || !mapRef.current || typeof ResizeObserver === 'undefined') {
      return undefined;
    }

    const observer = new ResizeObserver(() => {
      mapRef.current?.invalidateSize();
    });

    observer.observe(mapContainerRef.current);

    return () => {
      observer.disconnect();
    };
  }, []);

  useEffect(() => {
    if (!selectedKey || !mapRef.current || !layerStateRef.current.geojsonLayer) {
      return;
    }

    const layer = layerStateRef.current.layerByKey.get(selectedKey);
    if (!layer) {
      return;
    }

    layerStateRef.current.geojsonLayer.eachLayer(eachLayer => {
      const eachKey = normalizeDistrictToken(eachLayer.feature?.properties?.name || '');
      const district = districts.find(item => normalizeDistrictToken(item.name) === eachKey);
      eachLayer.setStyle({
        fillColor: district ? getRiskColor(district) : '#94a3b8',
        weight: eachKey === selectedKey ? 3 : 1.4,
        color: eachKey === selectedKey ? '#17324d' : '#ffffff',
        dashArray: eachKey === selectedKey ? '' : '3',
        fillOpacity: eachKey === selectedKey ? 0.88 : 0.76
      });
    });

    mapRef.current.flyToBounds(layer.getBounds(), {
      padding: [36, 36],
      duration: 0.8
    });
    layer.openPopup();
  }, [districts, selectedKey]);

  return <div id="map" ref={mapContainerRef} />;
}
