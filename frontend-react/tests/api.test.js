import assert from 'node:assert/strict';
import test from 'node:test';

globalThis.window = {
  HYDROGIS_API_BASE_URL: '',
  location: {
    hostname: 'floodgis-jaktim.up.railway.app',
    protocol: 'https:',
    search: ''
  },
  localStorage: {
    getItem: () => ''
  }
};

globalThis.document = {
  querySelector: () => null
};

const { buildApiUrl, buildPredictionEndpoints } = await import('../src/shared/api.js');

test('buildApiUrl anchors same-origin API paths at the domain root', () => {
  assert.equal(buildApiUrl('api/admin/overrides'), '/api/admin/overrides');
});

test('public predictions prefer the published snapshot over the live draft', () => {
  const endpoints = buildPredictionEndpoints();

  assert.equal(endpoints[0], '/api/predictions');
  assert.equal(endpoints[1], '/api/predictions/live');
});

