import assert from 'node:assert/strict';
import test from 'node:test';

import { conflictsBadge, flagsBadge, register } from '../../src/orberad_triage/static/badges.js';

const card = (triage) => ({ x: { triage } });

test('nothing for a card without flags or conflicts', () => {
  const odd = [{}, { x: {} }, card({}), card({ flags: [], conflicts: [] }), card({ flags: 'x' })];
  for (const found of odd) {
    assert.equal(flagsBadge(found), null);
    assert.equal(conflictsBadge(found), null);
  }
});

test('one flag has no count, several do', () => {
  const one = flagsBadge(card({ flags: [{ text: 'idle' }] }));
  assert.deepEqual(one, { glyph: '⚑', text: '', tone: 'warn', label: 'idle' });
  const two = flagsBadge(card({ flags: [{ text: 'a' }, { text: 'b' }] }));
  assert.equal(two.text, '2');
  assert.equal(two.label, 'a; b');
});

test('long labels are cut', () => {
  assert.equal(flagsBadge(card({ flags: [{ text: 'y'.repeat(500) }] })).label.length, 300);
});

test('partners are named', () => {
  const found = conflictsBadge(card({ conflicts: ['aaaaaa', 'bbbbbb'] }));
  assert.equal(found.label, 'Shares a checkout or branch with aaaaaa, bbbbbb');
});

test('register contributes the two badges', () => {
  const made = [];
  register({ points: { contribute: (point, item) => made.push([point, item.id, item.order]) } });
  assert.deepEqual(made, [
    ['core.badges', 'triage.flags', 60],
    ['core.badges', 'triage.conflicts', 61],
  ]);
});
