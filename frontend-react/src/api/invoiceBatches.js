import client from './client';

export const invoiceBatchesApi = {
  listProfiles: () =>
    client.get('/invoice-batches/profiles').then((r) => r.data),

  saveProfile: (body) =>
    client.put('/invoice-batches/profiles', body).then((r) => r.data),

  inspect: (file) => {
    const form = new FormData();
    form.append('file', file);
    return client
      .post('/invoice-batches/inspect', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      .then((r) => r.data);
  },

  create: ({ file, seriesParams, sheetName, columnMap, profileId }) => {
    const form = new FormData();
    form.append('file', file);
    form.append('series_params_json', JSON.stringify(seriesParams));
    if (sheetName) form.append('sheet_name', sheetName);
    if (columnMap) form.append('column_map_json', JSON.stringify(columnMap));
    if (profileId) form.append('profile_id', profileId);
    return client
      .post('/invoice-batches', form, {
        headers: { 'Content-Type': 'multipart/form-data' },
        timeout: 120000,
      })
      .then((r) => r.data);
  },

  list: () => client.get('/invoice-batches').then((r) => r.data),

  get: (batchId) =>
    client.get(`/invoice-batches/${batchId}`).then((r) => r.data),

  /** Zwraca kanoniczny ImportBatchResponse (nie pojedynczy wiersz). */
  patchRow: (batchId, rowId, body) =>
    client.patch(`/invoice-batches/${batchId}/rows/${rowId}`, body).then((r) => r.data),

  acknowledgeDuplicate: (batchId, rowId) =>
    client
      .post(`/invoice-batches/${batchId}/rows/${rowId}/acknowledge-duplicate`)
      .then((r) => r.data),

  /** Zwraca kanoniczny ImportBatchResponse po połączeniu. */
  merge: (batchId, rowIds, resolution) =>
    client
      .post(`/invoice-batches/${batchId}/merge`, {
        row_ids: rowIds,
        ...(resolution ? { resolution } : {}),
      })
      .then((r) => r.data),

  /** Zwraca kanoniczny ImportBatchResponse po rozłączeniu. */
  unmerge: (batchId, mergeGroupId) =>
    client
      .post(`/invoice-batches/${batchId}/unmerge/${mergeGroupId}`)
      .then((r) => r.data),

  commit: (batchId) =>
    client
      .post(`/invoice-batches/${batchId}/commit`, null, { timeout: 180000 })
      .then((r) => r.data),
};
