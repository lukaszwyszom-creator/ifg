import assert from 'node:assert/strict';
import test from 'node:test';
import { isValidNipChecksum, nipFormalError, normalizeNip } from './nip.js';

test('normalizeNip strips non-digits', () => {
  assert.equal(normalizeNip('526-025-09-95'), '5260250995');
});

test('isValidNipChecksum accepts known valid NIP', () => {
  assert.equal(isValidNipChecksum('5260250995'), true);
});

test('isValidNipChecksum rejects wrong checksum', () => {
  assert.equal(isValidNipChecksum('1234567890'), false);
});

test('nipFormalError does not claim KAS existence', () => {
  const msg = nipFormalError('1234567890');
  assert.match(msg, /sumy kontrolnej/i);
  assert.doesNotMatch(msg, /KAS|nadan|istniej/i);
});
