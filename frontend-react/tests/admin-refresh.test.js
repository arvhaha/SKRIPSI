import assert from 'node:assert/strict';
import test from 'node:test';

const { waitForAdminRefresh } = await import('../src/admin/refresh.js');

test('waitForAdminRefresh polls until the background refresh succeeds', async () => {
  const statuses = [
    { status: 'queued', message: 'Masuk antrean.' },
    { status: 'running', message: 'Sedang diproses.' },
    { status: 'success', message: 'Selesai.' }
  ];
  const messages = [];

  const result = await waitForAdminRefresh({
    loadStatus: async () => statuses.shift(),
    intervalMs: 0,
    timeoutMs: 100,
    onStatus: status => messages.push(status.message)
  });

  assert.equal(result.status, 'success');
  assert.deepEqual(messages, ['Masuk antrean.', 'Sedang diproses.', 'Selesai.']);
});

test('waitForAdminRefresh surfaces a background refresh error', async () => {
  await assert.rejects(
    waitForAdminRefresh({
      loadStatus: async () => ({ status: 'error', message: 'Open-Meteo gagal.' }),
      intervalMs: 0,
      timeoutMs: 100
    }),
    /Open-Meteo gagal/
  );
});
