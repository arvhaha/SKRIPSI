const ACTIVE_REFRESH_STATUSES = new Set(['queued', 'running']);

function sleep(milliseconds) {
  return new Promise(resolve => setTimeout(resolve, milliseconds));
}

export async function waitForAdminRefresh({
  loadStatus,
  intervalMs = 2000,
  timeoutMs = 930000,
  onStatus = () => {}
}) {
  const startedAt = Date.now();

  while (Date.now() - startedAt <= timeoutMs) {
    const refreshStatus = await loadStatus();
    onStatus(refreshStatus);

    if (refreshStatus?.status === 'success') {
      return refreshStatus;
    }

    if (refreshStatus?.status === 'error') {
      throw new Error(refreshStatus.message || 'Refresh sumber data gagal dijalankan.');
    }

    if (!ACTIVE_REFRESH_STATUSES.has(refreshStatus?.status)) {
      throw new Error('Status refresh backend tidak dikenali.');
    }

    await sleep(intervalMs);
  }

  throw new Error('Refresh belum selesai setelah 15 menit. Silakan cek kembali status backend.');
}
